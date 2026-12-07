#!/usr/bin/env bash
# Which model does user.Verified-Fleet route each metadata case to?
T='[{"type":"function","function":{"name":"get_weather","description":"Get weather","parameters":{"type":"object","properties":{"city":{"type":"string"}},"required":["city"]}}}]'
for md in '{"tool_error_streak":"0"}' '{"tool_error_streak":"1"}' '{"tool_error_streak":"3"}' '{"consent":"denied","tool_error_streak":"3"}'; do
  r=$(curl -s --max-time 280 http://localhost:13315/v1/chat/completions -H 'Content-Type: application/json' \
    -d "{\"model\":\"user.Verified-Fleet\",\"metadata\":$md,\"tools\":$T,\"messages\":[{\"role\":\"user\",\"content\":\"Weather in Paris? Use the tool.\"}],\"max_tokens\":600}")
  echo "$md -> $(echo "$r" | python3 -c 'import sys,json;d=json.load(sys.stdin);print(d.get("model"), "ERR:"+str(d.get("error"))[:200] if d.get("error") else "")')"
done
