-- Only room state and signaling use Redis. Media flows directly between participants.
local base, member, channel = KEYS[1], ARGV[1], ARGV[2]
local req = cjson.decode(ARGV[3])
local key, peers = base..':cast', base..':cast:peers'
local host, id = unpack(redis.call('HMGET',key,'member','id'))
local function emit(op,to,who)
  redis.call('PUBLISH',channel,cjson.encode({type=op,to=to,from=member,cast=id,
    peer=who,instance=req.instance or redis.call('HGET',key,'instance'),sdp=req.sdp}))
end
if req.op=='cast_disconnect' or (req.op=='cast_stop' and req.cast==id) then
  if host==member then redis.call('DEL',key,peers)
  elseif host and redis.call('ZREM',peers,member)>0 then emit('cast_leave',host,member) end
  return 'ok'
end
local raw=redis.call('GET',base)
if not raw then return 'expired' end
local state=cjson.decode(raw)
if not state.liveHls or req.instance~=(state.instance or state.room) then return 'expired' end
local currentHost=not state.hostMember or state.hostMember==member
if req.op=='cast_start' then
  if req.token~=state._owner or not currentHost then return 'forbidden' end
  if host and host~=member and redis.call('HGET',key,'owner')==state._owner then return 'busy' end
  redis.call('DEL',peers)
  redis.call('HSET',key,'member',member,'id',req.cast,'instance',req.instance,'owner',state._owner)
  redis.call('EXPIRE',key,18)
  return 'ok'
end
if not host or req.cast~=id or redis.call('HGET',key,'owner')~=state._owner or
    (state.hostMember and state.hostMember~=host) then return 'expired' end
if req.op=='cast_renew' and member==host then redis.call('EXPIRE',key,18);return 'ok' end
local now=tonumber(redis.call('TIME')[1])
redis.call('ZREMRANGEBYSCORE',peers,'-inf',now)
if req.op=='cast_join' and host~=member then
  if not redis.call('ZSCORE',peers,member) and redis.call('ZCARD',peers)>=8 then return 'full' end
  redis.call('ZADD',peers,now+25,member)
  redis.call('EXPIRE',peers,30)
  emit('cast_join',host,member)
elseif req.op=='cast_renew' and redis.call('ZSCORE',peers,member) then
  redis.call('ZADD',peers,now+25,member);redis.call('EXPIRE',peers,30)
elseif req.op=='cast_leave' and member~=host then
  redis.call('ZREM',peers,member);emit('cast_leave',host,member)
elseif req.op=='cast_offer' and member==host and redis.call('ZSCORE',peers,req.peer) then
  emit('cast_offer',req.peer,req.peer)
elseif req.op=='cast_answer' and member~=host and redis.call('ZSCORE',peers,member) then
  emit('cast_answer',host,member)
else return 'forbidden' end
return 'ok'
