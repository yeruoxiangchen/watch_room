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
local function reply(kind)
  return cjson.encode({type=kind, state=state, now=now})
end
local function commit(playback)
  if playback then state.version = state.version + 1 end
  state.revision = state.revision + 1
  state.queue = #queue > 0 and queue or nil
  state._owner = owner
  redis.call('SET', base, cjson.encode(state), 'EX', 86400)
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
  if state.mode == 'friends' then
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
local function advance(index)
  local nextItem = table.remove(queue, index)
  state.instance = state.room .. ":" .. (state.revision + 1)
  state.source, state.title = nextItem.source, nextItem.title
  redis.call('DEL',base..':duration')
  state.queueVersion = state.queueVersion + 1
  state.timeline = (state.timeline or 0) + 1
  resetBallot()
  return playback(0, true)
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
if op == 'sync' and viewer ~= '' then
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
  if expired then return commit(false) end
  return reply('state')
end
if op == 'invalid' then return reply('invalid') end
if op == 'enqueue' then
  local seen = base..':added:'..args.item
  if redis.call('EXISTS', seen) == 1 then return reply('state') end
  if #queue >= 24 then return reply('full') end
  table.insert(queue, {id=args.item, source=args.source, title=args.title})
  redis.call('SET', seen, '1', 'EX', 86400)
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
local authorized = not owner or ARGV[6] == owner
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
