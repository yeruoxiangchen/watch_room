-- Ephemeral room comments. Admission, replay suppression and publication are one Redis operation.
local room = redis.call('GET', KEYS[1])
if not room then return 'missing' end
local base = KEYS[1] .. ':danmaku:'
local nonce = base .. 'seen:' .. ARGV[1]
if redis.call('EXISTS', nonce) == 1 then return 'duplicate' end
local state = cjson.decode(room)
local timeline = state.timeline or 0
local chat = ARGV[8] == "chat"
if not chat and timeline ~= tonumber(ARGV[4]) then return 'moved' end
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
local pos = tonumber(ARGV[3])
local head = state.position
if state.playing then head = head + math.max(0, now - state.at)/1000 end
if not chat and pos > head + 1.5 then return 'moved' end
local member, group = base .. 'member:' .. ARGV[5], base .. 'room'
local function full(key, limit)
  redis.call('ZREMRANGEBYSCORE', key, '-inf', now - 10000)
  return redis.call('ZCARD', key) >= limit
end
if full(member, 5) or full(group, 60) then return 'limited' end
for _,key in ipairs({member,group}) do
  redis.call('ZADD', key, now, ARGV[1])
  redis.call('EXPIRE', key, 11)
end
redis.call('SET', nonce, '1', 'EX', 90)
local attendee=(state.attendees or {})[ARGV[5]]
local event=cjson.encode({type='comment', kind=chat and 'chat' or 'bullet', id=ARGV[1], text=ARGV[2],
    author=attendee and attendee.name or ('观众 '..string.sub(ARGV[5],1,4)),
    position=pos, timeline=timeline, created=now,
    program=state.liveHls and tonumber(ARGV[7]) > 0 and tonumber(ARGV[7]) or nil})
local history=base..'history'
redis.call('RPUSH',history,event)
redis.call('LTRIM',history,-100,-1)
redis.call('EXPIRE',history,86400)
redis.call('PUBLISH',ARGV[6],event)
return 'accepted'
