# Stylized facts 框架对照与建议集合

审阅日期：2026-09-05。依据当前代码、保存的 notebook 输出、results/SUMMARY.md、结果表及两份 PDF；没有重跑数据分析，也没有修改 sfcore/sffacts。本文中的缺陷是静态代码审查发现，尚未量化修正后的数值变化。

**文献辨识更正（2026-09-05）：** 先前回答把本地 `Maitrier et al. (2025).pdf` 与同作者另一篇论文混淆。本地文件是 *The Subtle Interplay between Square-root Impact, Order Imbalance & Volatility II: An Artificial Market Generator*（arXiv:2509.05065）。其 p5 Algorithm 1 是市场生成仿真；p16–17 的代理方法先分买卖，再抽取母单长度、指数等待时间，用 searchsorted 选择后续同向成交，并以时间阈值终止。它没有随机 trader 分配。本文下述 random-trader 方法来自另一篇 *Generating realistic metaorders from public data*（arXiv:2503.18199），作为新增候选仍有依据，但不能称为本地 PDF Algorithm 1–2 的复现。现有 run 方法只在“同向分组+时间约束”上接近本地算法，缺少其随机长度、随机等待及跳选；两套现有代码都没有完整实现本地算法。

## 1. 结论与研究边界

保留 sfcore/sffacts 作为主框架，把 proxy.ipynb 中有价值的检验移植为可重复、可对照的模块。不是用 notebook 替代框架，也不是要求所有曲线符合某个文献指数。

建议将集合分为：直接可观测市场统计（背景市场校准）、合成母单统计（代理检验）、受控执行实验（干预验证）。数据质量作为所有层共同的前提。每项输出可以是“支持”“不支持”“样本不足”“仅代理证据”，不能以标题预先决定结论。

当前 sfcore/sffacts 分析 Kraken BTC/USD：normal 为 2026-07-18—24（7 天，167.954 有效小时），stress 为 2026-07-26—08-02（8 天，191.956 小时）。proxy.ipynb 当前保存的是 2026-08-25 DOGE_USD；Sep 02 TCA.pdf 展示 SOL，二者不是同一组结果。ZJ PDF 展示 BTC/ETH/SOL/DOGE，不能把不同标的、来源和时间窗的数值直接比较成方法优劣。当前 normal/stress 标签是两段选定时期，不是已建立的普遍状态分类器。

## 2. proxy.ipynb 与主框架的实质差别

| 维度 | proxy.ipynb | sfcore/sffacts | 对解释的影响 |
|---|---|---|---|
| 分析范围 | 聚焦合成母单的规模、耗时、轨迹、衰减及指数关系 | Fact 5—14、16—17 加 Fact 1—3 代理 | 主框架已经覆盖大多数背景市场统计 |
| 基础交易单位 | 原始 is_trade 行，没有显式先聚合一笔主动订单的多个 fills | 同 packet、同方向 burst 聚合为 aggressive order，另保留 fills tape | 同一主动订单的多个成交回报不应被当作多个独立决策；burst 也仍是重构单位而非真实 order ID 保证 |
| 合成方法 | 随机分给 6 个 trader，再在各 trader 内连接同向成交串 | 全市场序列上的局部同向 run，间隔不超过 1s，容忍反向量至同向量的 0.5 倍 | 两种不同的分组算子，不能直接比较其 delta 并归因于市场状态 |
| 参与率 | 随机分配允许与其他 trader 的成交交织；当前未完整输出参与率面 | Q/(Q+contra)，构造导致至少约 2/3，当前中位数 1 | run 方法结构上不能覆盖低参与率执行 |
| 起止价格 | 首/末 child 所在行的 mid，没有在该 notebook 内验证其交易前后含义 | 起点为交换时间对齐的 pre-trade mid；终点为完成后 100ms 的 quote mid | 终点窗口及是否包含最后一笔成交效应不同 |
| 价格/订单簿处理 | 使用输入中已存在的报价列；收到时间排序；重复时间默认保留首行 | L3 重构、packet 边界、深度窗口剔除、ghost repair、snapshot 检验、交易前报价对齐 | 主框架不只是“深度更多”，它也为 impact/OFI 提供测量口径 |
| 规模归一化 | 当天总量 V_D | 整段 regime 的 ADV | 一周内活跃度变化可能被 regime 单一尺度掩盖；应提供逐日归一化敏感性 |
| 波动归一化 | 日内高低价差/起始价 | 60s log-return 标准差乘 sqrt(1440)，以 bps 表示 | Y 的数值不可直接比较；range 是 Maitrier 原文使用的简便尺度，不应把它本身称作错误 |
| 正负冲击 | 多数拟合先筛选个体 I_norm>0；shuffle 图例外 | 先保留正负和零，再按规模求均值；log 拟合才排除非正箱均值 | 前者估计正冲击条件样本，后者更接近整体 signed response；二者估计对象不同 |
| 规模拟合 | 约 44 个对数区间，SEM 加权的连续分段幂律 | 12 个分位数箱，单幂律及对数模型 | 需同样本、同损失尺度比较，不能只对比指数 |
| 耗时 | Y_scaled 对 T 分箱回归、个体 log 联合回归和交互项 | 原始 impact 对 duration 的散点及分箱均值；记录 rate/participation | 主框架并没有完成“控制 Q 后检验 T”的正式 Fact 4 |
| 执行轨迹 | 汇总所有 child 点后按 phi 分箱，规模归一化，筛正终点 | 每个 parent 插值至统一 phi 网格，再等权平均原始 bps，至少 5 children | notebook 各 phi 处父单组成/权重可变；框架思路较合理但 pre/post 和网格仍需修正 |
| 衰减 | z=(t-t_start)/T，1—2，事后从峰值拟合 propagator | 固定秒数/主动订单数，最长 1800s；有随机起点 drift control | 两种时间轴互补；不能拿 z=2 与完成后 10min 判定同一事实 |
| 稳健性 | 一次方向打乱；随机分配未固定 seed；无跨 seed 误差 | 固定 seed 的 8 次随机起点 control；没有方向打乱或 mapping ensemble | 两种 control 回答不同问题，应该同时保留 |
| 推断 | 分箱 SEM、curve_fit covariance、部分 HC3 | 多数 SEM、OLS/HC0、ACF 简单噪声线 | 都未系统处理重叠事件和时间相关性；多次随机 mapping 不是新增独立市场数据 |

源代码：sffacts/fact_meta_impact.py、sfcore/stats.py、sfcore/context.py、sfcore/book.py、proxy.ipynb。

另一篇 *Generating realistic metaorders from public data* 定义首价为第一笔 child 前、末价为最后 child 后下一笔 market order 前，并逐日构造随机 trader；这是 random-trader 候选应复现的基准，而非本地 PDF 的 Algorithm 1–2。随机映射提供统计代理，不等于识别真实投资者的母单。参见 [Maitrier et al., arXiv:2503.18199, Algorithm 1–2 / §2](https://arxiv.org/html/2503.18199v1)。若目标是复现本地 PDF，应额外实现 p17 的时间阈值算法，不能以 notebook 的 mapping 代替。

## 3. 两份 PDF 的逐项覆盖情况

| 来源（PDF 页码从 1 起） | 内容 | 主框架现状 | 建议 |
|---|---|---|---|
| ZJ p1–3 | 盘口示例、基本统计、到达间隔均值/中位数 | fact00/05/06 有大部分盘口与量统计；缺正式到达间隔模块 | 到达过程应补分布与聚集性，不能只列均值 |
| ZJ p4 | Intraday patterns | fact06、17 已覆盖，且含时间加权 | 保留；“没有普遍 U 型”不等于“没有日内结构” |
| ZJ p5 | Spread distribution | fact06 已有事件/时间两套加权 | 无需另立新 fact |
| ZJ p6 | L1 depth distribution | tape 有 bid_qty/ask_qty，但未输出完整绝对深度分布 | 扩展 fact05，特别是低分位/薄队列概率；QI 分布不能替代绝对深度 |
| ZJ p7 | 各档深度 vs 到对手最优价的 tick 距离 | fact05 是不同 bps 带内累计均值 | 可加细粒度 profile，但必须统一“档位序号/价格距离/累计或单档”的定义 |
| ZJ p8、10 | Δmid~OFI；beta 与逆深度 | fact08 已有，但为 50 quote-event block 和 10bps 总深度 | 增加同秒数窗口、L1 与 10bps 深度两种定义；先修复窗口边界 |
| ZJ p9 | OFI vs TFI vs 联合模型 | 缺 TFI 以及增量解释力比较 | P0 新增；同窗同样本同尺度比较 |
| ZJ p11 | 方向长记忆 | fact10 已有 aggressive/fill 两种粒度 | 保留；补逐日稳定性和依赖稳健置信区间 |
| ZJ p12–13 | R(l)；按成交量条件化 | fact09 已有及 size 分组 | 不重复实现；补统一 bps、状态条件化 |
| ZJ p14 | 同向延续/反向切换条件下的 R+(1)、R−(1) | fact11 有按 sign flip 条件化的收益 ACF，但不是此条件响应 | P0 扩展 fact09；两个统计量不能互相替代 |
| TCA p1–2 | 分段幂律，小规模平台与大规模凹性 | 只有单幂律/对数 | 增加分段候选，不能预设平台等于纯噪声或预定阈值 |
| TCA p3–4 | 耗时依赖；与 0.5−delta 比较 | 有原始耗时图，无联合条件检验 | P0 补完整 Fact 4；指数关系作为机制假设，不作必过标准 |
| TCA p5 | 打乱方向破坏冲击曲线 | 未有方向随机化；已有 drift control | P0 增加两种不同强度的 null；报告 permutation 分布 |
| TCA p6 | 峰值滞后、按执行时长缩放的衰减及 propagator | 有绝对时间衰减，无 z 轴拟合 | 增加 z 轴及按 T 分组的曲线 collapse；先排除时间对齐伪影 |

两份 PDF 是比较对象和待验证结论来源，不是应强制复现的真值。ZJ p8 BTC 的 OFI R² 为 0–0.59%，主框架 fact08 的 OFI/return 相关约 0.61/0.63（对应 R² 约 0.38/0.39）。来源、时间窗、盘口状态、同步规则均不同，现在无法认定哪个市场“由成交而非报价驱动”。TFI 与 OFI 还可能共享成交造成的队列变化；增量预测力也不等于因果贡献。

## 4. 建议保留的完整集合：原编号延续到 21

以下优先级以“为执行/清算仿真建立合理背景市场和验证标准”为目的。无需把每个子指标单独编号。

| Fact | 科学问题/检验集合 | 当前覆盖及下一步 | 优先级/证据层 |
|---|---|---|---|
| 0 | 数据质量：报价有效性、交易方向、延迟、窗口截断、重构误差、断档、观测时长 | 已有，补受 repair/断档影响的统计敏感性和版本溯源 | P0 前提 |
| 1 | 母单终点冲击随规模的函数形状、阈值及状态依赖 | run 代理已有；新增随机 mapping；同尺度比较线性/单幂律/分段/对数候选 | P0 代理/干预 |
| 2 | 执行轨迹：impact 随体积进度 phi 及时间进度 z 的形状 | 修复轨迹位置；parent 等权；单独估计轨迹指数，不强制等于终点 delta | P0 代理/干预 |
| 3 | 结束后价格响应、峰值延迟、回落速度与尺度 | 保留秒/事件轴，补 z 轴、匹配 control、固定样本及模型对比 | P0 代理/干预 |
| 4 | 规模—耗时—参与率影响面 | 目前只有描述；补联合条件均值、2D 分箱及 coverage | P0 代理/干预 |
| 5 | 即时流动性成本、可见深度、L1 薄队列和平均盘口形状 | 扩展 L1 分布/深度下尾、side asymmetry、profile、cost 可成交率 | P0 直接 |
| 6 | 价差分布、极端价差、与深度/不平衡/波动的条件关系 | 已有，保留事件与时间加权 | P0 直接 |
| 7 | 大主动单后的流动性恢复：spread、原受冲击侧 depth、虚拟成本 | 修复固定侧；补成本恢复而不仅 spread；报告峰值与恢复阈值 | P0 直接 |
| 8 | OFI、TFI 对同时期价格变化的解释力及深度依赖 | 补 TFI/联合模型、1/5/10/30/60s 与事件时间双轴 | P0 直接 |
| 9 | 单主动单响应 R(l)，按 size、sign history、state 条件化 | 已有基础；新增 R+/R−、run length 条件 | P0 直接 |
| 10 | 订单方向持续性、ACF、同向串长度 | 已有 ACF；补 run-length 和日际稳定性 | P0 直接 |
| 11 | 收益短期相关、variance ratio、不同时间尺度扩散 | 已有 VR/ACF；可补 sigma(tau) 和有效 H(tau)，不称其长程 Hurst 已被识别 | P0 直接 |
| 12 | 大交易与事前流动性状态的关联 | 已有；保留事件加权对照，加匹配时段/活动度控制 | P1 直接 |
| 13 | QI 对下一次非零价格变动及固定时距方向的预测 | 已有固定事件 horizon；补下一次非零 move、覆盖率、多数类基线、按日留出验证 | P1 直接 |
| 14 | 波动聚集、持续性及跨尺度变化 | 已有；补分日/时段稳健性，不强求历史 minute/hour 指数 | P0 直接 |
| 15 | 跨市场锚定、价差与传导 | 单 Kraken 数据不能识别；有同步第二市场/参考价后再开 | 条件扩展 |
| 16 | 成交尺寸分布、尾部与整数聚集 | 已有 fills/aggressive 粒度；补尾部阈值敏感性及 mark 与 state 的联合分布 | P1 直接 |
| 17 | 24/7 小时/星期结构 | 已有小时图；补 daily dispersion，按有效小时归一化；更多周后再论稳定 seasonality | P1 直接 |
| 18（新增） | 收益分布：左右厚尾、偏度、极端变动、时间聚合后的形状 | 缺失；1s/10s/60s/5min 的标准化 CCDF、QQ、尾分位及超阈概率 | P0 直接 |
| 19（新增） | 交易到达与活动聚集：interarrival、count variance/mean、count ACF | 缺失；使用 aggressive order，并对照 fills 的机械聚集；条件化时段/状态 | P0 直接 |
| 20（新增） | 可见挂单流：新增/减量/撤出、位置、存续时间、状态依赖 | 需 ingest 新增事件/lifecycle 记录；不能把 delete 全叫 cancel | P1；若要校准 maker 行为则升 P0 |
| 21（新增） | 可观测执行成本：effective/realized spread、markout、成本尾部 | fact09 只有平均 effective half-spread；补逐笔和 horizon 分解、条件分布 | P0 TCA 直接；parent IS 为代理/干预 |

收益厚尾是独立于成交量厚尾和波动聚集的检验，不能以 Fact 14/16 代替。已有 Bitcoin LOB 文献也分别研究这些性质，见 [Schnaubelt, Rende & Krauss (2019)](https://www.mdpi.com/1911-8074/12/1/25)。Fact 19/20/21 的优先级是本次根据仿真校准用途提出的设计建议，不表示两份 PDF 已经逐项验证它们。

## 5. 最有价值的补充如何落地

### 5.1 Fact 8：同一个窗口中的 OFI、TFI 和联合模型

在对齐的同一窗口内构造 TFI=sum(sign_i*qty_i)，OFI=sum(e_n)，响应使用对应端点的 mid return。主比较为 Δm~OFI、Δm~TFI、Δm~OFI+TFI，并可增加 OFI/L1_depth、TFI/depth 等状态模型。

比较同一留出日期上的 RMSE/R²、系数稳定性和 TFI/OFI 的增量解释力。须区分“同期解释”与“预测下一窗口”：前者不应直接称可交易 alpha。控制窗口中的 quote/trade 覆盖率，避免仅用端点快照差近似完整 OFI。

### 5.2 Fact 9：前一笔方向条件响应

定义 R±(l)=E[epsilon_i*(m_(i+l)−m_i)/m_i*1e4 | epsilon_(i−1)*epsilon_i=±1]。同时报告原始及控制 size、spread、depth 后的差异；统一 pre-trade 或 post-trade 价格约定。

这与 fact11 的“价格变动 ACF，在 sign flip 子样本内计算”不是一回事。R+>R− 本身也不能证明“切换交易不会开启趋势”；需要检查成交前基准、后续流和状态构成。

### 5.3 Fact 1—4：双代理，而不是替换原代理

保留 run method 为对照，新建 mapping method：逐日固定 session、以 aggressive orders 为主输入、预设 trader 数 N 和权重分布、多个 seed。可设 N={4,6,10,20} 为起始敏感性网格，权重均匀/幂律；这些是工程建议，不是文献要求。不要调到 delta≈0.5 为止。

统一中间表字段：regime/date/method/seed/parent_id/sign/start/end/child_indices/Q/T/V_day/sigma_day/V_window/participation/pre_mid/end_mid/quality_flags。统计 Q、T、child count、参与率的覆盖范围和跨日截断。

逐日构造后汇总整周，既保留周样本优势，又不把一天尺度公式直接换成周总量。报告 day-specific 与 regime-wide normalization 两种口径。

主估计保留 signed impact。可以在 Q×T 分箱均值层或原始 signed-response 尺度拟合条件均值；log 个体正值回归只能另列为条件子样本结果。也可另报 P(I>0|Q,T,state)，区分方向一致概率与正值幅度。

T、Q 和参与率 eta=Q/V_window 不是彼此独立的实验控制变量；先报告联合支持域，不能机械地把所有派生变量塞进回归就声称独立识别。若要识别速度效果，应在仿真中固定 Q 和市场初态、受控改变 T/执行轨迹。

### 5.4 随机对照与 z 轴衰减

保留两类 null：固定 parent 窗口的方向随机化/时间错位，检验方向—收益关系；打乱原始方向并重建 parent，检验全流程中的序列结构。后者同时改变 parent 长度、Q、T，需报告新旧 population 差异。随机 trader mapping 的 seed 敏感性是第三类构造稳健性，不应混称 null。

衰减同时报绝对秒、主动单数和 z=(t−start)/T；按 T 组看曲线能否 collapse。采用统一最大 horizon 的完整 cohort，并辅以 horizon-specific cohort 和 n(h)；两者区别透明报告。比较原始均值、相同时段/状态匹配控制后的均值。

propagator、指数/其他简单模型都是候选。峰值若从本样本选择，置信区间应包含该步骤；同时报预定结束点拟合和峰值拟合，避免只展示最佳衰减片段。beta 不直接等于终点 impact exponent。

### 5.5 补足背景市场的三项缺口

收益分布（18）：用不跨数据断档的 clock bars，分日估计波动后标准化；报告双尾概率、极端分位、随尺度变化。数据仅一至两周，罕见小时/日级尾部只能描述，不强行估精确渐近指数。

到达过程（19）：交换时间逆序需明确重排/剔除规则，不取绝对值伪造正间隔。同 timestamp 的零间隔及 receipt packet batching 单独报告。比较 interarrival 分布、每窗计数 Fano factor 和自相关；过度离散可由非平稳强度造成，不能直接宣称 Hawkes 自激已证实。

挂单动态（20）：记录可见 add/modify/delete 的位置、量、订单年龄、离开观测窗口、snapshot reset、repair 等原因。delete 可能对应成交；scroll-out/repair 不是真撤单；初始 snapshot 中订单年龄左截断，离窗和数据结束右删失。先报告可见活动，再谈可识别的 cancel hazard。当前三张 tape 不保留完整生命周期，需重建缓存。

### 5.6 Fact 21：把价格冲击与实际付出的成本分开

令 v_i 为主动订单 VWAP，m_i 为 pre-trade mid，s_i 为方向。定义半价差口径：

- effective cost E_i = s_i*(v_i−m_i)/m_i*1e4；
- signed markout M_i(h) = s_i*(m_(i+h)−m_i)/m_i*1e4；
- realized component R_i(h) = s_i*(v_i−m_(i+h))/m_i*1e4。

同一分母下 E_i=M_i(h)+R_i(h)。不要把半价差与 full effective spread 的 2 倍惯例混用。无真实 parent 标签时，parent VWAP 对 arrival mid 的 shortfall 只能是合成代理；没有手续费字段时明确为 gross cost。仿真中的真实 parent IS、未完成风险和 liquidation amplification 另列为干预输出。

## 6. 应先修正的现有实现与报告口径

1. **不同响应尺度的 R² 被直接相减。** sfcore/stats.py:52 的 fit_loglog 在 log(y) 上算 R²，:81 的 fit_log_model 在 y 上算 R²；fact_meta_impact.py:447 将两者相减并宣称模型优劣。必须改为同样本、同响应尺度上的预测误差；若做信息准则需一致似然。当前结果不足以据此说对数优于幂律。

2. **event-time 恢复跟踪的侧会随未来交易方向改变。** fact07_resiliency.py:65–89 先按每行自身 sign 构造 consumed，再取 consumed[j]。若起始冲击为卖单、后续为买单，就从 bid depth 换到 ask depth。应始终按起始事件 sign 选择 j 时刻同一侧。现有“34/21 笔后深度恢复”应修复后重报。

3. **OFI/return block 少对齐一次价格变化。** fact08_ofi.py:69–80 中 ofi block 含 block 第一行相对上一行的变化，dmid 却从 block 第一行价格开始。改为 n 次 e_n 对应 n 次 mid 变化，统一起止。另：当前 inverse-depth 用 10bps 总深度，只能叫深度依赖扩展；补 L1 深度才能贴近最优队列 OFI 的尺度。

4. **衰减终点越界不会被现有索引条件排除。** fact_meta_impact.py:268–269：query 超过最后 timestamp 时，searchsorted−1 仍给最后合法索引；pos<size 为真。应检查 t_end+h<=last_valid_timestamp，以及断档/会话边界；control 同样处理。fact07 的 clock profile 也有类似观测末端问题。

5. **轨迹 x/y 的交易前后含义不同，且 50%/100% 标签不准确。** fact_meta_impact.py:212 用含当前 child 的 cum volume，:213 用该 child 的 pre-trade mid。需统一成交前进度或读成交后价格，并处理反向插入带来的重复 phi。当前网格是 .05,.15,…,.95；摘要实际取 .45/.95，却标为 .50/1.00。必须包含/插值到精确 .5 和 1。

6. **control 的随机起点不是均匀时钟时间。** fact_meta_impact.py:250 均匀抽 quote 索引，偏向活跃时段；控制收益从随机起点算 h，而目标从 parent start 算至 end+h（包含 T）。需要明确要扣的是执行后增量漂移还是完整路径背景收益，并匹配对应时长、时段和状态。现有“drift-adjusted”不能叫因果冲击。

7. **深度 tape 的时钟可用性要扩展。** sfcore/book.py:626 只在 top-of-book 改变时发 quote；10bps depth 即使单独变化也未必发出。因此已有 quote tape 不能精确重建每个任意时刻的深度恢复。新增 depth-change/state tape 或每 packet 所需统计，保留完整覆盖标记。

8. **推断和状态比较。** SEM/HC0/HC3 主要针对横截面或异方差，不解决事件重叠与 serial dependence；按连续时间 block 做 bootstrap，展示逐日离散程度。normal/stress 的 top1% 阈值不同，需同时比较固定 BTC/notional/相对深度阈值。只有一个 normal 和一个 stress 时段，不能把期间差异当作普遍状态因果效应。

9. **时间修复及预测指标。** context.py:70 将 exchange time 做 maximum.accumulate，这不等同于重排序；应报告修复范围并做排除敏感性。fact13 准确率只在非零未来收益上计算，需同时报覆盖率、类别比例、多数类基线及按日留出，而非一律将 50% 当充分基线。

这些问题不意味着所有框架结果失效，但影响的行不能作为精确校准靶标直接使用。以上不是对全项目的穷尽 bug 审计。

## 7. 实施顺序和完成标准

**阶段 A：先修口径。** 修复上面 1—5 项并重跑相应模块；保留旧输出版本。把“peak”区分实际峰值和预定义 completion response；补末端有效样本数、相同尺度模型得分。

**阶段 B：不重构大数据即可增加的高收益检验。** Fact8 TFI 联合比较、Fact9 R+/R−、Fact18 收益尾部、Fact19 交易到达、Fact21 成本/markout，及 Fact4 Q–T 条件分析。L1 event-weighted 分布可先用 quotes；时间加权的完整 packet 分布需要 ingest accumulator，不能冒充现有 quote 样本是完整 time-weighted 状态。

**阶段 C：代理稳健性。** 新增逐日 random mapping、固定 seeds、双代理、方向 null、z 轴衰减和分段候选；所有方法使用同一套价格/尺度/筛选规则。论文式 next-market-order 末价与 100ms 末价作为明确不同的敏感性。

**阶段 D：一次性扩展 ingest。** 增加 depth-only changes/时间加权 L1 直方图/可见事件生命周期；再做 Fact20 和精确深度/成本恢复。不需要为每个新图重复扫描原始数据。

每个 fact 至少保存：定义与单位、时钟/端点、条件与分母、样本数及覆盖率、逐日/整体估计、依赖稳健 CI、normal/stress 差异、一个基础 null 或对照、数据/参数版本、结论等级。表格可以长，但主报告只保留每个 fact 的关键曲线和一至两个指标。

当上述直接可测集合齐备、Fact1—4 有两种透明代理与稳健性、并对不可识别项明确边界时，即可称为“单市场 crypto TCA/仿真用途的完整工作集合”。跨市场 Fact15、真实 parent 的永久冲击、清算连锁放大属于后续有额外数据或受控仿真才能验证的层，不应伪造观测证据。

## 8. 不宜设为必须匹配的目标

- delta=0.5、Y 在固定区间、beta=0.2 或永久保留 2/3：用作候选参考，不是每个 proxy/市场/时间尺度的 pass line。
- gamma=0.5−delta 或 H−delta*nu：额外模型关系，不是新增独立 stylized fact；估计量的条件样本必须一致。
- “Crypto 没有 intraday patterns”：应检验时段结构及日际稳定性，而非预设无结构。
- “TFI 胜过 OFI，所以市场由成交因果驱动”：相关/预测比较不能直接完成因果分解。
- “负 signed impact 是脏数据”：负值可以是正常价格变化，个体筛正会改变目标总体。
- “合成订单是已识别的真实母单”“回落就是纯机械冲击”：均超出可识别范围。

## 9. 核对来源

- [主框架 README](README.md)、[配置](config.py)、[保存结果](results/SUMMARY.md)、[原优先级说明](prioritized_crypto_tca_stylized_facts.md)。README 的方法描述不自动代表实现已经无误，本文以代码为准。
- [proxy.ipynb](proxy.ipynb)。当前保存 DOGE 输出：delta2=.2473、gamma=.1942、中心化联合 gamma=.2114、beta=.1141。
- [Stylied facts ZJ.pdf](Stylied%20facts%20ZJ.pdf)，14 页；已核对文字及 L1/profile/OFI-vs-TFI 图。
- [Sep 02 TCA.pdf](Sep%2002%20TCA.pdf)，6 页，SOL；p4 图 gamma≈.16、delta2≈.30，不能替换 notebook DOGE 数值。
- [Maitrier et al., Generating realistic metaorders from public data](https://arxiv.org/html/2503.18199v1)：随机映射代理、起止价格、日内 range 尺度以及模型检验出处；不是本地同名 PDF。关于耗时的 sqrt(T) 抵消讨论出现在该文 §3.2；将其推广为任意 delta 的 0.5−delta 仍需本文已列明的假设。
- [本地 PDF 对应论文：An Artificial Market Generator](https://arxiv.org/abs/2509.05065)：p5 Algorithm 1 为仿真生成；p16–17/Algorithm 2 为分方向、随机长度、随机等待、带时间阈值的 proxy 构造。应与上一条明确区分。
- [Cont, Kukanov & Stoikov](https://arxiv.org/abs/1011.6402)：OFI 及深度关系的原始研究。
- [Schnaubelt, Rende & Krauss](https://www.mdpi.com/1911-8074/12/1/25)：Bitcoin LOB、收益分布及流动性统计的原始研究。
