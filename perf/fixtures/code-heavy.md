# Code-Heavy Fixture

This fixture contains several large code fences to stress the parser together
with the syntax highlighter.

## JavaScript

```javascript
function fibonacci(n) {
  if (n <= 1) return n;
  const memo = new Map();
  const fib = (k) => {
    if (k <= 1) return k;
    if (memo.has(k)) return memo.get(k);
    const v = fib(k - 1) + fib(k - 2);
    memo.set(k, v);
    return v;
  };
  return fib(n);
}

async function fetchJson(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "content-type": "application/json", ...opts.headers },
    signal: opts.signal,
  });
  if (!res.ok) throw new Error("HTTP " + res.status);
  return res.json();
}

```

## Python

```python
def tokenize(text):
    tokens = []
    current = []
    for ch in text:
        if ch.isspace():
            if current:
                tokens.append("".join(current))
                current = []
        else:
            current.append(ch)
    if current:
        tokens.append("".join(current))
    return tokens


class StreamBuffer:
    def __init__(self, interval_ms=16):
        self._buf = []
        self._interval_ms = interval_ms
        self._scheduled = False

    def append(self, chunk):
        self._buf.append(chunk)
        if not self._scheduled:
            self._scheduled = True
            self._schedule()

```

## C++

```cpp
#include <vector>
#include <string>
#include <unordered_map>

template <typename T>
class RingBuffer {
public:
    explicit RingBuffer(size_t cap) : cap_(cap), data_(cap) {}

    void push(T value) {
        if (size_ == cap_) { head_ = (head_ + 1) % cap_; } else { ++size_; }
        tail_ = (tail_ + 1) % cap_;
        data_[tail_] = std::move(value);
    }

private:
    size_t cap_;
    size_t head_ = 0;
    size_t tail_ = 0;
    size_t size_ = 0;
    std::vector<T> data_;
};

```

## Repeat

### Block 1

```javascript
// variant 0
function fibonacci(n) {
  if (n <= 1) return n;
  const memo = new Map();
  const fib = (k) => {
    if (k <= 1) return k;
    if (memo.has(k)) return memo.get(k);
    const v = fib(k - 1) + fib(k - 2);
    memo.set(k, v);
    return v;
  };
  return fib(n);
}

async function fetchJson(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "content-type": "application/json", ...opts.headers },
    signal: opts.signal,
  });
  if (!res.ok) throw new Error("HTTP " + res.status);
  return res.json();
}

```

### Block 2

```javascript
// variant 1
function fibonacci(n) {
  if (n <= 1) return n;
  const memo = new Map();
  const fib = (k) => {
    if (k <= 1) return k;
    if (memo.has(k)) return memo.get(k);
    const v = fib(k - 1) + fib(k - 2);
    memo.set(k, v);
    return v;
  };
  return fib(n);
}

async function fetchJson(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "content-type": "application/json", ...opts.headers },
    signal: opts.signal,
  });
  if (!res.ok) throw new Error("HTTP " + res.status);
  return res.json();
}

```

### Block 3

```javascript
// variant 2
function fibonacci(n) {
  if (n <= 1) return n;
  const memo = new Map();
  const fib = (k) => {
    if (k <= 1) return k;
    if (memo.has(k)) return memo.get(k);
    const v = fib(k - 1) + fib(k - 2);
    memo.set(k, v);
    return v;
  };
  return fib(n);
}

async function fetchJson(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "content-type": "application/json", ...opts.headers },
    signal: opts.signal,
  });
  if (!res.ok) throw new Error("HTTP " + res.status);
  return res.json();
}

```

### Block 4

```javascript
// variant 3
function fibonacci(n) {
  if (n <= 1) return n;
  const memo = new Map();
  const fib = (k) => {
    if (k <= 1) return k;
    if (memo.has(k)) return memo.get(k);
    const v = fib(k - 1) + fib(k - 2);
    memo.set(k, v);
    return v;
  };
  return fib(n);
}

async function fetchJson(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "content-type": "application/json", ...opts.headers },
    signal: opts.signal,
  });
  if (!res.ok) throw new Error("HTTP " + res.status);
  return res.json();
}

```

### Block 5

```javascript
// variant 4
function fibonacci(n) {
  if (n <= 1) return n;
  const memo = new Map();
  const fib = (k) => {
    if (k <= 1) return k;
    if (memo.has(k)) return memo.get(k);
    const v = fib(k - 1) + fib(k - 2);
    memo.set(k, v);
    return v;
  };
  return fib(n);
}

async function fetchJson(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "content-type": "application/json", ...opts.headers },
    signal: opts.signal,
  });
  if (!res.ok) throw new Error("HTTP " + res.status);
  return res.json();
}

```

### Block 6

```javascript
// variant 5
function fibonacci(n) {
  if (n <= 1) return n;
  const memo = new Map();
  const fib = (k) => {
    if (k <= 1) return k;
    if (memo.has(k)) return memo.get(k);
    const v = fib(k - 1) + fib(k - 2);
    memo.set(k, v);
    return v;
  };
  return fib(n);
}

async function fetchJson(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "content-type": "application/json", ...opts.headers },
    signal: opts.signal,
  });
  if (!res.ok) throw new Error("HTTP " + res.status);
  return res.json();
}

```

