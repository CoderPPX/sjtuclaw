# 实现一个 LRU Cache 的完整方案

我先分析需求，然后给出实现、测试和复杂度分析。这个问题在面试中非常
经典，考察的是对哈希表和链表的理解，以及对"时间局部性"的工程直觉。

## 需求分析

LRU（Least Recently Used）缓存需要支持 O(1) 的 get 和 put 操作。数据结构
上我们用 **双向链表 + 哈希表** 的组合：

- 哈希表负责 O(1) 定位节点；
- 双向链表维护访问顺序，最近访问的节点移到头部；
- 满容量时淘汰链表尾部的节点（最久未使用）。

## 实现

```python
class LRUCache:
    def __init__(self, capacity: int):
        self.capacity = capacity
        self.cache: dict[int, _Node] = {}
        self.head = _Node(0, 0)   # sentinel
        self.tail = _Node(0, 0)   # sentinel
        self.head.next = self.tail
        self.tail.prev = self.head

    def get(self, key: int) -> int:
        if key not in self.cache:
            return -1
        node = self.cache[key]
        self._move_to_head(node)
        return node.value

    def put(self, key: int, value: int) -> None:
        if key in self.cache:
            node = self.cache[key]
            node.value = value
            self._move_to_head(node)
            return
        if len(self.cache) >= self.capacity:
            self._evict()
        node = _Node(key, value)
        self.cache[key] = node
        self._add_to_head(node)

    def _move_to_head(self, node: _Node) -> None:
        self._unlink(node)
        self._add_to_head(node)

    def _add_to_head(self, node: _Node) -> None:
        node.prev = self.head
        node.next = self.head.next
        self.head.next.prev = node
        self.head.next = node

    def _unlink(self, node: _Node) -> None:
        node.prev.next = node.next
        node.next.prev = node.prev

    def _evict(self) -> None:
        last = self.tail.prev
        if last is self.head:
            return
        self._unlink(last)
        del self.cache[last.key]
```

注意哨兵节点的使用可以避免大量空指针判断，这也是工程上推荐的做法。
如果去掉哨兵，_evict 和 _add_to_head 里到处都是 None 判断，代码会明显
变丑，而且更容易出 bug。

## 复杂度

| 操作 | 平均复杂度 | 最坏复杂度 |
| --- | --- | --- |
| get | O(1) | O(1) |
| put | O(1) | O(1) |
| 空间 | O(capacity) | O(capacity) |

## 为什么不用数组实现

如果使用数组 + 线性扫描，get 是 O(n)，在海量数据下不可接受。缓存命中率
公式为 $hit\_rate = \frac{hit}{hit + miss}$，当 $n$ 很大时 O(n) 扫描的
代价会被放大到 $$O(n \times k)$$，其中 $k$ 是查询次数。这就是为什么
工业界的缓存库（比如 Redis 的近似 LRU、Memcached）都围绕哈希表设计。

## 边界情况

1. 容量为 1 时每次 put 都会淘汰；
2. 更新已存在的 key 不应改变容量计数；
3. 淘汰后必须同时从哈希表和链表中移除，否则会出现幽灵节点；
4. get 一个不存在的 key 返回 -1，且不改变任何结构。

## 测试

```python
def test_lru_basic():
    cache = LRUCache(2)
    cache.put(1, 1)
    cache.put(2, 2)
    assert cache.get(1) == 1
    cache.put(3, 3)      # evicts key 2
    assert cache.get(2) == -1
    assert cache.get(3) == 3

def test_lru_update_refreshes_order():
    cache = LRUCache(3)
    cache.put(1, 1)
    cache.put(2, 2)
    cache.put(3, 3)
    cache.get(1)          # 1 becomes most recent
    cache.put(4, 4)       # evicts key 2
    assert cache.get(2) == -1
    assert cache.get(1) == 1

def test_lru_capacity_one():
    cache = LRUCache(1)
    cache.put(1, 1)
    cache.put(2, 2)
    assert cache.get(1) == -1
    assert cache.get(2) == 2
```

以上测试覆盖了插入、命中、更新、淘汰、容量为 1 五个核心场景。

## 复杂度分析再讨论

为什么 get 也要移动节点？因为 LRU 的语义是"最近使用"，读取本身也是一种
使用。如果只更新 put 不更新 get，那么一个频繁读取但从不写入的 key 会一直
占据缓存头部，导致真正的热点被错误淘汰。这也是面试官通常会追问的点。

## 延伸：线程安全

Python 的 GIL 让上面的实现天然原子，但如果是 Java/C++，就要考虑：

1. 用 `synchronized` / 互斥锁保护整个操作；
2. 或者用读写锁，让 get 并发执行；
3. 更高端的做法是 `ConcurrentLinkedHashMap` 的分段思想。

```java
class LRUCache extends LinkedHashMap<Integer, Integer> {
    private final int capacity;
    public LRUCache(int capacity) {
        super(capacity, 0.75f, true);
        this.capacity = capacity;
    }
    @Override
    protected boolean removeEldestEntry(Map.Entry<Integer, Integer> e) {
        return size() > capacity;
    }
}
```

Java 的 LinkedHashMap 自带 accessOrder 模式，三行就能实现 LRU——这说明
选对数据结构可以极大简化实现。

## 总结

LRU 缓存的本质是"时间局部性"的工程实现，双链表 + 哈希表是最经典的
解法。要点有三个：O(1) 定位、O(1) 移动、正确的淘汰语义。掌握它不仅能
应付面试，也能帮你理解 Redis、操作系统页面置换等真实系统的设计取舍。


---

# 第二个话题：分布式缓存的一致性

承接上面的 LRU 讨论，当缓存被部署到多台机器时，一致性就变成了新的问题。

## 缓存穿透、击穿与雪崩

- **穿透**：查询一个不存在的数据，每次都打到数据库；
- **击穿**：热点 key 过期瞬间，大量请求打到数据库；
- **雪崩**：大量 key 同时过期，数据库瞬间被压垮。

## 解决方案对比

| 方案 | 适用场景 | 成本 |
| --- | --- | --- |
| 布隆过滤器 | 穿透 | 低 |
| 互斥锁 / 单飞 | 击穿 | 中 |
| 过期时间加随机抖动 | 雪崩 | 低 |
| 多级缓存 | 全部 | 高 |

## 一致性保证

```text
写操作:
  1. 更新数据库
  2. 删除缓存 (而不是更新缓存)

读操作:
  1. 先查缓存
  2. 未命中则查数据库
  3. 回填缓存并设置过期时间
```

这种"旁路缓存"模式（Cache-Aside）是工程上最稳妥的默认选择。
