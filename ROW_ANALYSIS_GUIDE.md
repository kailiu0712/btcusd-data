# 如何逐行分析，而不必阅读 book.py

## 判断

**研究层可以，而且应该简化成表格逐行处理；原始 Kraken L3 增量流不能直接当作完整报价表。**

推荐保留一次性的重构层，用小而明确的分析表作为日常接口。新比较入口 `run_metaorder_comparison.py` 只读取现有 parquet，不导入 book.py，不需要 Numba，也不重扫原始流。两篇论文的分组算法都在 `sfcore/metaorder_proxies.py`，是普通 NumPy/Python。

## 三种“一行”不能混用

| 表 | 一行的含义 | 能否直接求 mid/分组？ |
|---|---|---|
| 原始 Kraken L3 | 一个 add/modify/delete/trade/snapshot 事件 | 单行通常只有某个订单价格和数量，没有完整 best bid/ask；不能把 price 当 mid |
| proxy.ipynb 的输入 | 有 bid_px_0/ask_px_0 等已附加报价列的事件/成交行 | 可以计算 mid，但仍要验证报价是成交前还是后、同时间顺序及 trade side 含义 |
| cache/trades.parquet | 一个同 packet 同向成交 burst，已附加 pre-trade book | 最适合作为 market-order 近似；不保证一个 burst 就是一个真实 taker ID |
| cache/fills.parquet | 一笔成交回报 | 适合 fill 分布；同一主动单可拆出多个回报，不是独立决策 |

只使用原始 trade 的 price 可以研究成交价收益、方向及规模；它不是中间价收益，会包含价差和扫档的影响。若供应商另有经过验证的 L1/TAQ 表，可以用它替换重构输出做不需要深度的 tests；不能仅因 notebook 的代码短，就省略缺失的盘口状态。

## 新接口怎么用

先在 VS Code 运行 `run_metaorder_comparison.py`。设置集中在 `config.py` 的 `METAORDER_COMPARISON`。它会生成：

```text
results/metaorder_comparison/
  README.md                         结果对照及测量口径
  comparison.csv                    跨 seed 汇总
  summary.csv                       每个 seed 的数值
  comparison_normal.png             六面板对比
  comparison_stress.png
  analysis_rows_normal.parquet       验证后的主动订单行
  analysis_rows_stress.parquet
  parents_*.parquet                  每个母单与 child 行索引
  size_curves.csv / trajectories.csv / decay.csv
  surface_*.csv                     有符号冲击的 Q×T 条件均值
  daily_metrics.csv / coverage.csv / input_audit.csv / manifest.json
```

在工作目录为 `Stylized facts` 的 notebook 中：

```python
import numpy as np
import pandas as pd
from sfcore.metaorder_proxies import build_parents

trades = pd.read_parquet(
    'results/metaorder_comparison/analysis_rows_normal.parquet'
)
day = trades.loc[trades['day'] == trades['day'].iloc[0]].reset_index(drop=True)

# 每个结果数组都是 day.iloc 的行位置。
random_groups = build_parents(
    day, 'random_traders', np.random.default_rng(7), n_traders=6
)
threshold_groups = build_parents(
    day, 'time_threshold', np.random.default_rng(7),
    mean_wait_s=5, mu=1.5, max_children=1000, max_target_delay_s=4
)

group = next(g for g in random_groups if len(g) >= 2)
children = day.iloc[group]
Q = children['qty'].sum()
T = (children['ts_ns'].iloc[-1] - children['ts_ns'].iloc[0]) / 1e9
```

这已经是 notebook 式的逐行处理。计算 impact 时仍须选正确末价：第一笔前的 mid 与最后 child 后的价格，不是直接取最后 child 的 pre-mid。新比较模块集中处理这个端点；分析导出的 parents 表更不容易出现 off-by-one。

## 两篇论文的实现约定

- March / arXiv:2503.18199：随机 trader，逐 trader 同向串。主设置 N=6，N=20 为敏感性；3 个固定 seed。均匀 trader 权重，不调参追求 delta=.5。
- September / arXiv:2509.05065：先分方向，抽目标 child 数，按指数等待时间用 searchsorted 跳到下一笔，再做目标时间 overshoot 截止。P(s) 取离散截断 s^(-1-mu)，mu=1.5、s_max=1000。平均等待 5/20 秒为预设适配参数；论文仿真的 phi 数字不直接当 Kraken 的每秒执行强度。
- September 伪代码是 forward scan：跳过的行保持未分配。新实现忠于此流程，并输出覆盖率，不悄悄将跳过的行全部重新拼成更多母单。
- 旧 run 逻辑只做对照，但用统一价格/日尺度/完成点重新计算；旧 SUMMARY 的数字不能直接与新表比较。

## 此次对“直接按 fill 行”的实际对照

两种论文算法的主参数都额外在 fill 粒度运行。先按 receipt/side/组内出现次序匹配成交组，再验证成交数量、总量和 VWAP。两种粒度使用同一订单集合；每个 fill 继承该订单的 exchange time 和 pre-mid，明确不是新增独立价格观测。源 fills 的 warm-up 行会被排除。

这个对照隔离了 child 粒度的影响，但不是复现未知供应商 L1 表的全部语义。多 fills 的一笔扫单若被分配给不同 synthetic trader，产生的母单人口、持续时间和指数都会变；若数值不同，不表示“更接近平方根”的那种自动更正确。

## book.py 为什么复杂：按职责阅读

```text
reader.py                    解析原始事件、价格转 ticks、订单 ID 编码
    ↓
ingest.py                    分批读文件，保持跨批次状态，写 parquet
    ↓
book.py / BookState          保存当前活跃订单、每档总量及诊断计数
    ↓
process_chunk                按事件更新；packet 边界计算一致的盘口
    ├─ _order_insert/remove  某笔挂单新增、变更、消失
    ├─ _drop_level           100 档可见窗口与 ghost 修复
    ├─ _walk_side            从最优价向外求深度与虚拟 VWAP 成本
    ├─ pre-trade ring        跨频道按 exchange time 找交易前盘口
    └─ 输出 trades/quotes/fills 与时间加权统计
```

复杂度有两类：

1. **数据语义需要的复杂度。** modify/delete 要知道旧订单位置和数量；离开可见窗口未必有 delete；packet 内可能短暂 crossing；成交频道与报价频道有延迟。这些必须保留或用独立、经过验证的报价源替代。
2. **性能优化引入的复杂度。** Numba、整数槽位 S/F、哈希表、链表式订单存储、大量数组参数，主要是为全周上亿事件的速度服务。研究者不应在每次改一个 fact 时读这些实现。

最合理的可读性改进是强化这条边界，而不是把整个 optimized kernel 重写为 pandas。若以后重构内核，应先写小样本的 dict 参考实现，逐 packet 与当前内核/权威 snapshot 对照，再迁移。参考实现是检验 oracle，不适合直接替代全量执行而忽略性能。

## 必须保留的验证与限制

- 新比较不绕过重构质量问题；它使用已有的重构后数据。当前修复规则、snapshot agreement 的限制仍存在。
- cache 可能含不一致的日期范围；始终检查日期，不把 fills 的 burst_idx 直接当 trades 的当前行号。此次发现旧摘要订单数与实际测量日期的 trades 行数不同，新输出按当前输入记录。
- 每种母单算法使用逐日 session；午夜是人为边界，不是 crypto 休市，需作为约定报告。
- 负/零 signed impact 保留；positive-only 的 delta 另列，只说明筛选效应。
- seed 标准差只是构造敏感性，不能当作独立市场样本的置信区间。新报告保留逐日指标，不宣称正式显著性。
- 对 quote-only 的微观事件顺序、fill-only 的 inherited 时间，不能做超出 feed 分辨率的解释。

**推荐工作流：重构一次 → 验证与保存清楚的行表 → 在行表上实现论文算法 → 统一端点/归一化/样本筛选 → 对比结果。**
