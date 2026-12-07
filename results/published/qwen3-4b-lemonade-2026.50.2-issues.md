### llamacpp-hrx: json_object fails on Qwen3-4B-HRX while llamacpp:rocm, llamacpp:vulkan, llamacpp:cpu, flm:npu pass (cross-build difference)

Lemonade 2026.50.2, binary `/var/cache/lemonade/bin/llamacpp-hrx/hrx/bin/llama-server`.
Result: 0/3 runs passed. 

What went wrong: content is not JSON (Expecting value): '```json\n{\n  "name": "Python",\n  "year": 1991\n}\n```'

Reproduce (same request passes on the engines named above):

```bash
lemonade load Qwen3-4B-HRX
curl -s http://localhost:13305/v1/chat/completions -H 'Content-Type: application/json' -d '{"model": "Qwen3-4B-HRX", "messages": [{"role": "user", "content": "Return a JSON object with keys \"name\" (string) and \"year\" (integer) describing the programming language Python."}], "response_format": {"type": "json_object"}, "temperature": 0, "max_tokens": 2048, "enable_thinking": false}'
```

Reply excerpt:

~~~
```json
{
  "name": "Python",
  "year": 1991
}
```
~~~

### loom:hrx: json_object fails on Qwen3-4B-Loom while llamacpp:rocm, llamacpp:vulkan, llamacpp:cpu, flm:npu pass (cross-build difference)

Lemonade 2026.50.2, binary `/var/cache/lemonade/bin/loom/releases/v0.3.0/loom-serve`.
Result: 0/3 runs passed. 

What went wrong: content is not JSON (Expecting value): '```json\n{\n  "name": "Python",\n  "year": 1991\n}\n```'

Reproduce (same request passes on the engines named above):

```bash
lemonade load Qwen3-4B-Loom
curl -s http://localhost:13305/v1/chat/completions -H 'Content-Type: application/json' -d '{"model": "Qwen3-4B-Loom", "messages": [{"role": "user", "content": "Return a JSON object with keys \"name\" (string) and \"year\" (integer) describing the programming language Python."}], "response_format": {"type": "json_object"}, "temperature": 0, "max_tokens": 2048, "enable_thinking": false}'
```

Reply excerpt:

~~~
```json
{
  "name": "Python",
  "year": 1991
}
```
~~~

### loom:hrx: json_schema fails on Qwen3-4B-Loom while llamacpp:rocm, llamacpp:vulkan, llamacpp:cpu, llamacpp-hrx pass (cross-build difference)

Lemonade 2026.50.2, binary `/var/cache/lemonade/bin/loom/releases/v0.3.0/loom-serve`.
Result: 0/3 runs passed. 

What went wrong: content is not JSON (Expecting value): 'Paris is a city that embodies the perfect blend of history, art, culture, and romance. Known as the "City of Light" (La '

Reproduce (same request passes on the engines named above):

```bash
lemonade load Qwen3-4B-Loom
curl -s http://localhost:13305/v1/chat/completions -H 'Content-Type: application/json' -d '{"model": "Qwen3-4B-Loom", "messages": [{"role": "user", "content": "Describe Paris."}], "response_format": {"type": "json_schema", "json_schema": {"name": "city", "schema": {"type": "object", "properties": {"city": {"type": "string"}, "population_millions": {"type": "number"}, "landmarks": {"type": "array", "items": {"type": "string"}, "minItems": 2}}, "required": ["city", "population_millions", "landmarks"], "additionalProperties": false}, "strict": true}}, "temperature": 0, "max_tokens": 2048, "enable_thinking": false}'
```

Reply excerpt:

~~~
Paris is a city that embodies the perfect blend of history, art, culture, and romance. Known as the "City of Light" (La Ville Lumière), it is a place where the past and present coexist in harmony, and where every corner tells a story.

### **History and Culture**
Paris is one of the oldest cities in
~~~

### flm:npu: json_schema fails on qwen3-4b-FLM while llamacpp:rocm, llamacpp:vulkan, llamacpp:cpu, llamacpp-hrx pass (cross-build difference)

Lemonade 2026.50.2, binary `flm`.
Result: 0/3 runs passed. 

What went wrong: content is not JSON (Expecting ',' delimiter): '{  \n  "city": "Paris",  \n  "landmarks": [  \n    "Eiffel Tower",  \n    "Louvre Museum",  \n    "Notre-Dame Cathedral",  \n '

Reproduce (same request passes on the engines named above):

```bash
lemonade load qwen3-4b-FLM
curl -s http://localhost:13305/v1/chat/completions -H 'Content-Type: application/json' -d '{"model": "qwen3-4b-FLM", "messages": [{"role": "user", "content": "Describe Paris."}], "response_format": {"type": "json_schema", "json_schema": {"name": "city", "schema": {"type": "object", "properties": {"city": {"type": "string"}, "population_millions": {"type": "number"}, "landmarks": {"type": "array", "items": {"type": "string"}, "minItems": 2}}, "required": ["city", "population_millions", "landmarks"], "additionalProperties": false}, "strict": true}}, "temperature": 0, "max_tokens": 2048, "enable_thinking": false}'
```

Reply excerpt:

~~~
{  
  "city": "Paris",  
  "landmarks": [  
    "Eiffel Tower",  
    "Louvre Museum",  
    "Notre-Dame Cathedral",  
    "Sainte-Chapelle",  
    "Montmartre",  
    "Seine River",  
    "Arc de Triomphe",  
    "Musée d'Orsay",  
    "Palace of Versailles",  
    "Saint-Michel-Port"  
  ],  
  "p
~~~

### loom:hrx: stop_sequence fails on Qwen3-4B-Loom while llamacpp:rocm, llamacpp:vulkan, llamacpp:cpu, llamacpp-hrx pass (cross-build difference)

Lemonade 2026.50.2, binary `/var/cache/lemonade/bin/loom/releases/v0.3.0/loom-serve`.
Result: 0/3 runs passed. 

What went wrong: generation ran past the stop string: '1  \n2  \n3  \n4  \n5  \n6  \n7  \n8  \n9  \n10  \nDONE'

Reproduce (same request passes on the engines named above):

```bash
lemonade load Qwen3-4B-Loom
curl -s http://localhost:13305/v1/chat/completions -H 'Content-Type: application/json' -d '{"model": "Qwen3-4B-Loom", "messages": [{"role": "user", "content": "Count from 1 to 10, one number per line, then write the word DONE."}], "stop": ["6"], "temperature": 0, "max_tokens": 2048, "enable_thinking": false}'
```

Reply excerpt:

~~~
1  
2  
3  
4  
5  
6  
7  
8  
9  
10  
DONE
~~~

### flm:npu: stop_sequence fails on qwen3-4b-FLM while llamacpp:rocm, llamacpp:vulkan, llamacpp:cpu, llamacpp-hrx pass (cross-build difference)

Lemonade 2026.50.2, binary `flm`.
Result: 0/3 runs passed. 

What went wrong: generation ran past the stop string: '1  \n2  \n3  \n4  \n5  \n6  \n7  \n8  \n9  \n10  \nDONE'

Reproduce (same request passes on the engines named above):

```bash
lemonade load qwen3-4b-FLM
curl -s http://localhost:13305/v1/chat/completions -H 'Content-Type: application/json' -d '{"model": "qwen3-4b-FLM", "messages": [{"role": "user", "content": "Count from 1 to 10, one number per line, then write the word DONE."}], "stop": ["6"], "temperature": 0, "max_tokens": 2048, "enable_thinking": false}'
```

Reply excerpt:

~~~
1  
2  
3  
4  
5  
6  
7  
8  
9  
10  
DONE
~~~
