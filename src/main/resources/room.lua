local raw = redis.call('GET', KEYS[1])
if not raw then return '{"type":"missing"}' end
local state = cjson.decode(raw)
local owner = state._owner
state._owner = nil
local clock = redis.call('TIME')
local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
local op, version, member = ARGV[1], tonumber(ARGV[2]), ARGV[5]
local base = KEYS[1]
local live, pending = base..':members', base..':pending'
local viewers, electorate, votes = base..':viewers', base..':eligible', base..':votes'
local viewer = ARGV[7]
local args = cjson.decode(ARGV[8])
-- Old rooms have neither playlist nor revision. Their room ID identifies the initial film.
state.instance = state.instance or state.room
state.revision = state.revision or state.version
state.queueVersion = state.queueVersion or 0
local queue = state.queue or {}
-- Upgrade public Bilibili entries saved by the iframe-based player.
local function upgradeMedia(item)
  local roomId = item.embed and string.match(item.embed, '^/api/bilibili/live/(%d+)/player$')
  if roomId then
    item.embed, item.liveHls, item.liveUrl = '', true, '/api/bilibili/live/' .. roomId .. '/index.m3u8'
  end
  if item.embed and string.match(item.embed, '^https://player%.bilibili%.com/') then item.embed = '' end
end
upgradeMedia(state)
for _,item in ipairs(queue) do upgradeMedia(item) end
local liveTarget
local function reply(kind)
  local cast
  if op=='sync' and state.liveHls then
    local info=redis.call('HMGET',base..':cast','member','id','owner','instance')
    if info[1] and info[3]==owner and info[4]==state.instance and
        (not state.hostMember or state.hostMember==info[1]) then cast=info[2] end
  end
  return cjson.encode({type=kind, state=state, now=now, liveTarget=liveTarget, hostCast=cast})
end
local function commit(playback)
  if playback then state.version = state.version + 1 end
  state.revision = state.revision + 1
  state.queue = #queue > 0 and queue or nil
  state._owner = owner
  if state.deputyMember then redis.call('EXPIRE',base..':deputy',86400) end
  if state.fixedRoom then redis.call('SET',base,cjson.encode(state))
  else redis.call('SET',base,cjson.encode(state),'EX',86400) end
  state._owner = nil
  local msg = reply('state')
  redis.call('PUBLISH', ARGV[4], msg)
  return msg
end
local function resetBallot()
  redis.call('DEL', electorate, votes)
  state.ballot = nil
end
local function playback(pos, resume)
  state.position, state.at, state.playing, state.waitUntil = pos, now, resume, nil
  if state.mode == 'friends' and not state.liveHls then
    redis.call('DEL', pending)
    if resume then
      redis.call('ZREMRANGEBYSCORE', live, '-inf', now)
      redis.call('ZUNIONSTORE', pending, 1, live)
      redis.call('EXPIRE', pending, 15)
      state.waitUntil, state.playing = now + 6000, false
    end
  end
  return commit(true)
end
-- The ledger for an idle room is its paused source, queue and position. Only
-- live attendees advance the clock; a lost node cannot accrue hours of viewing.
local function finishShow(stoppedAt)
  local pos=state.position
  if state.playing then pos=pos+math.max(0,stoppedAt-state.at)/1000 end
  local duration=tonumber(redis.call('GET',base..':duration'))
  if duration then pos=math.min(pos,duration) end
  state.gathering=true
  state.livePaused=nil
  for _,person in pairs(state.attendees or {}) do person.confirmed=false end
  redis.call('DEL',pending,base..':hls:expires',base..':hls:offset',base..':lastSeen')
  resetBallot()
  return playback(pos,false)
end
local function advance(index, autoplay)
  local nextItem = table.remove(queue, index)
  redis.call('DEL','wr:bili:grant:'..state.room)
  state.instance = state.room .. ":" .. (state.revision + 1)
  state.source, state.title, state.embed = nextItem.source, nextItem.title, nextItem.embed
  state.livePaused = nil
  state.liveHls, state.liveUrl = nextItem.liveHls, nextItem.liveUrl
  redis.call('DEL',base..':duration',base..':hls:expires',base..':hls:offset')
  state.queueVersion = state.queueVersion + 1
  state.timeline = (state.timeline or 0) + 1
  resetBallot()
  if state.gathering then
    for _,person in pairs(state.attendees or {}) do person.confirmed=false; person.device="loading" end
  end
  return playback(0, not state.liveHls and not state.gathering and autoplay ~= false and (not state.embed or state.embed == ''))
end
if state.mode == 'friends' then
  if op == 'leave' then
    redis.call('ZREM', live, member)
    redis.call('ZREM', pending, member)
  else
    redis.call('ZADD', live, now + 20000, member)
    redis.call('EXPIRE', live, 30)
  end
end
local attendanceChanged = false
do
  local roster = state.attendees or {}
  local leases, secrets = base..':attendance', base..':hostCandidates'
  local function remove(id)
    if roster[id] then
      attendanceChanged=true; roster[id]=nil
      if id==state.hostMember then state.claimAfter=now+20000 end
    end
    redis.call('ZREM',leases,id)
    redis.call('HDEL',secrets,id)
  end
  for _,id in ipairs(redis.call('ZRANGEBYSCORE',leases,'-inf',now)) do remove(id) end
  -- If Redis has expired the entire lease set, the persisted snapshot may still list old connections.
  for id,_ in pairs(roster) do
    if not redis.call('ZSCORE',leases,id) then remove(id) end
  end
  state.attendees=roster
  local wasPresent=roster[member]~=nil
  if op=='leave' then remove(member) end
  if state.fixedRoom and state.partySize and not state.gathering then
    if attendanceChanged and not next(roster) then
      local lastSeen=tonumber(redis.call('GET',base..':lastSeen')) or state.at
      local finished=finishShow(op=='leave' and wasPresent and now or lastSeen)
      if op~='attend' then return finished end
    elseif op=='sync' and roster[member] then
      redis.call('SET',base..':lastSeen',now)
    end
  end
  if op=='attend' then
    if args.instance~=state.instance then return reply('conflict') end
    if not roster[member] and redis.call('ZCARD',leases)>=64 then return reply('full') end
    local prior=roster[member]
    local confirmed=args.confirmed and (args.device=='ready' or args.device=='external')
    if not prior or prior.name~=args.name or prior.confirmed~=confirmed or prior.device~=args.device then
      roster[member]={name=args.name, confirmed=confirmed, device=args.device}
      attendanceChanged=true
    end
    redis.call('ZADD',leases,now+20000,member)
    redis.call('EXPIRE',leases,60)
    if #ARGV[6]==36 then redis.call('HSET',secrets,member,ARGV[6]);redis.call('EXPIRE',secrets,60) end
    if owner==ARGV[6] and (state.hostMember~=member or state.claimAfter) then
      state.hostMember=member; state.claimAfter=nil; attendanceChanged=true
    end
    if state.deputyMember and redis.call('GET',base..':deputy')==ARGV[6] and state.deputyMember~=member then
      state.deputyMember=member; attendanceChanged=true
    end
    if attendanceChanged then return commit(false) end
    return reply('state')
  end
  if not (state.partySize or state.hostOnly) and (op=='startShow' or op=='endShow' or op=='handoff' or op=='claimHost' or op=='cancelDeputy' or op=='nominateDeputy') then return reply('invalid') end
  local function clearDeputy()
    redis.call('DEL',base..':deputy')
    state.deputyMember=nil
  end
  local function transfer(target,credential)
    redis.call('DEL','wr:bili:grant:'..state.room)
    owner=credential; state.hostMember=target; state.claimAfter=nil
    clearDeputy()
    return commit(false)
  end
  if op=='claimHost' then
    if member~=state.deputyMember or not roster[member] or redis.call('GET',base..':deputy')~=ARGV[6] then return reply('forbidden') end
    if not state.claimAfter or now<state.claimAfter or roster[state.hostMember] then
      if attendanceChanged then commit(false) end
      return reply('hostPresent')
    end
    return transfer(member,ARGV[6])
  end
  if op=='startShow' or op=='endShow' or op=='handoff' or op=='nominateDeputy' or op=='cancelDeputy' then
    if not owner or ARGV[6]~=owner then return reply('forbidden') end
    if op=='cancelDeputy' then clearDeputy();return commit(false) end
    if op=='handoff' or op=='nominateDeputy' then
      local candidate=redis.call('HGET',secrets,args.target)
      if not roster[args.target] or not candidate or candidate==owner then return reply('conflict') end
      if op=='handoff' then return transfer(args.target,candidate) end
      redis.call('SET',base..':deputy',candidate,'EX',86400)
      state.deputyMember=args.target
      return commit(false)
    end
    if not roster[member] or args.instance~=state.instance or version~=state.version then return reply('conflict') end
    if op=='endShow' then
      if not state.fixedRoom or not state.partySize or state.gathering then return reply('conflict') end
      return finishShow(now)
    end
    if not state.gathering then return reply('conflict') end
    state.gathering=false
    if state.fixedRoom then redis.call('SET',base..':lastSeen',now) end
    local duration=tonumber(redis.call('GET',base..':duration'))
    local pos=(duration and state.position>=duration) and 0 or state.position
    return playback(pos,state.source~='' and not state.liveHls and (not state.embed or state.embed==''))
  end
  if state.gathering and (op=='play' or op=='seek' or op=='replay' or op=='ended' or op=='voteSkip') then
    return reply('waiting')
  end
end
-- Frame offset = program time minus server time of presentation. Comparing
-- offsets compares pictures at one instant even when reports arrive apart.
if state.liveHls and (op == 'sync' or op == 'leave') then
  local kind = args.liveSample and args.liveSample.kind or 'pdt'
  local lane = base..':hls:'..(state.instance or state.room or '')..':'..kind
  local expires, offsets = lane..':expires', lane..':offset'
  for _,id in ipairs(redis.call('ZRANGEBYSCORE',expires,'-inf',now)) do
    redis.call('ZREM',offsets,id)
  end
  redis.call('ZREMRANGEBYSCORE',expires,'-inf',now)
  local sample = args.liveSample
  if op == 'sync' and not state.gathering and not state.livePaused and version == state.version and sample and sample.instance == state.instance
      and sample.frameAt >= now-1500 and sample.frameAt <= now+200 and sample.program > 0
      and sample.program < 8640000000000000 then
    redis.call('ZADD',offsets,sample.program-sample.frameAt,member)
    redis.call('ZADD',expires,sample.frameAt+2500,member)
    redis.call('EXPIRE',expires,4)
    redis.call('EXPIRE',offsets,4)
  else
    redis.call('ZREM',offsets,member)
    redis.call('ZREM',expires,member)
  end
  local top = redis.call('ZREVRANGE',offsets,0,0,'WITHSCORES')
  if top[1] then
    liveTarget = {kind=kind,member=top[1],program=now+tonumber(top[2]),at=now,
      untilMs=tonumber(redis.call('ZSCORE',expires,top[1])),instance=state.instance}
  end
end
if op == 'sync' and viewer ~= '' then
  if not state.fixedRoom and redis.call('TTL',base)<3600 then redis.call('EXPIRE',base,86400);redis.call('EXPIRE',base..':deputy',86400) end
  redis.call('ZREMRANGEBYSCORE', viewers, '-inf', now)
  redis.call('ZADD', viewers, now + 20000, viewer)
  redis.call('EXPIRE', viewers, 30)
end
local expired = state.ballot and state.ballot.untilMs <= now
if expired then resetBallot() end
if op == 'sync' or op == 'ready' or op == 'leave' then
  if state.waitUntil then
    if op == 'ready' and version == state.version then redis.call('ZREM', pending, member) end
    if now >= state.waitUntil or redis.call('ZCARD', pending) == 0 then
      state.at = math.min(now, state.waitUntil) + 300
      state.playing = true
      state.waitUntil = nil
      redis.call('DEL', pending)
      return commit(true)
    end
  end
  if expired or attendanceChanged then return commit(false) end
  return reply('state')
end
if op == 'invalid' then return reply('invalid') end
if op == 'enqueue' then
  local seen = base..':added:'..args.item
  if redis.call('EXISTS', seen) == 1 then return reply('state') end
  if #queue >= 24 then return reply('full') end
  table.insert(queue, {id=args.item, source=args.source, title=args.title, embed=args.embed, liveHls=args.liveHls, liveUrl=args.liveUrl})
  redis.call('SET', seen, '1', 'EX', 86400)
  if state.source == '' then return advance(1, false) end
  state.queueVersion = state.queueVersion + 1
  return commit(false)
end
if op == 'voteSkip' then
  if args.instance ~= state.instance or args.queueVersion ~= state.queueVersion then return reply('conflict') end
  if #queue == 0 then return reply('empty') end
  redis.call('ZREMRANGEBYSCORE', viewers, '-inf', now)
  if not redis.call('ZSCORE', viewers, viewer) then return reply('ineligible') end
  if not state.ballot then
    if redis.call('ZCARD', viewers) < 2 then return reply('tooFew') end
    redis.call('ZUNIONSTORE', electorate, 1, viewers)
    redis.call('EXPIRE', electorate, 35)
    state.ballot = {count=0, required=math.floor(redis.call('ZCARD', electorate)/2)+1, untilMs=now+30000}
  end
  if not redis.call('ZSCORE', electorate, viewer) then return reply('ineligible') end
  if redis.call('SADD', votes, viewer) == 0 then return reply('state') end
  redis.call('EXPIRE', votes, 35)
  state.ballot.count = state.ballot.count + 1
  if state.ballot.count >= state.ballot.required then return advance(1) end
  return commit(false)
end
local authorized = not state.hostOnly or not owner or ARGV[6] == owner
if state.liveHls and (op == 'play' or op == 'pause') then
  if not authorized then return reply('forbidden') end
  if state.gathering then return reply('waiting') end
  if version ~= state.version then return reply('conflict') end
  local paused = op == 'pause'
  if (state.livePaused == true) == paused then return reply('state') end
  state.livePaused = paused or nil
  redis.call('DEL',base..':hls:expires',base..':hls:offset')
  return commit(true)
end
if (state.liveHls or state.source == '' or (state.embed and state.embed ~= '')) and (op == 'play' or op == 'pause' or op == 'seek' or op == 'replay' or op == 'ended' or op == 'duration') then
  return reply('invalid')
end
if op == 'duration' then
  if not authorized then return reply('forbidden') end
  if args.instance ~= state.instance then return reply('conflict') end
  redis.call('SET', base..':duration', tostring(args.duration), 'EX', 86400)
  return reply('state')
end
if not authorized and op ~= 'ended' then return reply('forbidden') end
if op == 'moveUp' or op == 'moveDown' or op == 'removeItem' or op == 'playItem' or op == 'next' then
  if args.instance ~= state.instance or args.queueVersion ~= state.queueVersion then return reply('conflict') end
  if #queue == 0 then return reply('empty') end
  if op == 'next' then return advance(1) end
  local index
  for i,item in ipairs(queue) do if item.id == args.item then index = i; break end end
  if not index then return reply('conflict') end
  if op == 'playItem' then return advance(index) end
  if op == 'removeItem' then table.remove(queue,index)
  else
    local target = index + (op == 'moveUp' and -1 or 1)
    if not queue[target] then return reply('conflict') end
    queue[index], queue[target] = queue[target], queue[index]
  end
  -- A vote should never silently start endorsing a different next film.
  resetBallot()
  state.queueVersion = state.queueVersion + 1
  return commit(false)
end
if state.version ~= version then return reply('conflict') end
local pos = state.position
if state.playing then pos = pos + math.max(0, now - state.at) / 1000 end
if op == 'ended' then
  local duration = tonumber(redis.call('GET',base..':duration')) or (authorized and args.duration)
  if not duration then return reply('forbidden') end
  if args.instance ~= state.instance or not state.playing or math.abs(duration - args.duration) > 0.35
      or pos + 0.35 < duration then return reply('conflict') end
  if #queue > 0 then return advance(1) end
  return playback(duration, false)
end
local resume = state.playing or state.waitUntil ~= nil
if op == 'seek' then pos = tonumber(ARGV[3])
elseif op == 'play' then resume = true
elseif op == 'pause' then resume = false
elseif op == 'replay' then pos = 0; resume = true
else return redis.error_reply('invalid operation') end
if op == 'seek' or op == 'replay' then state.timeline = (state.timeline or 0) + 1 end
return playback(pos,resume)
