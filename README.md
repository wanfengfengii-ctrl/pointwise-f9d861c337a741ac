# 社区地图折页工作室

上游提供一幅展阅地图的左右印版测量稿。校样员核算留边，领班挑选双方可用的接缝，台员独立试套并制作，验收员凭两张首执签存成品。展阅员按合页号查询实际宽度和双页出处。

## 运行

使用 Python 3.11 标准库。在项目根目录执行 `python3 -B check_project.py` 运行完整回归。标准入口由项目控制台物化时提供。直接运行原套件可用 `python3 -B -m unittest discover -v`。执行 `python3 -B -m demo` 启动四个独立本机 HTTP 监听端，用合成样例完成真实的签发、离线制作和重开复领。演练先断言测量和交件，然后输出一条包含实测结果的业务记录。测试和演练使用独立的临时档案。

手动运行时，可在四个终端分别执行下列命令。档案各用一个路径，签发与两台共用同一个领用件校验值。这里的校验值用于本机合成记录。

```text
python3 -B -m app.workshop issuer --db issuer.sqlite3 --port 8100 --claim-key foldout-local
python3 -B -m app.workshop left --db left.sqlite3 --port 8101 --claim-key foldout-local
python3 -B -m app.workshop right --db right.sqlite3 --port 8102 --claim-key foldout-local
python3 -B -m app.workshop joins --db joins.sqlite3 --port 8103 --claim-key foldout-local --left-url http://127.0.0.1:8101 --right-url http://127.0.0.1:8102
```

## 一天的工作

1. 校样员登记 `samples/day.json` 中的两页和候选样式。一份规格固定纸样值及样式修订，订正时发行新规格号。安装默认 A、B 可重跑，保留已发布修订及自定义样式。
2. 生成逐页校样。以原纸左边为零点，反向走纸将坐标 `x` 换成 `W−x`，版面终点换算后重新排序。左、右页施工带分别为 `[W−w,W]` 和 `[0,w]`。计算净距时同时避开版面和印位。先判超纸宽，再判碰印刷，最后判留边不足。净距恰好满足最小留边时通过，两页无共同样式时也能按号查看校样。
3. 领班指定校样上左右都可用的一个固定样式，签发同时生成本单左右两张台单。
4. 每台按侧领取，再把有签封的领用原件装载至本侧。领取和装载之间中断时可重取同一原件补装。两侧均未领取时可作废。任何一侧已经领取时，另一侧仍可领取。
5. 台员使用原纸整数毫米坐标录入试套。接缝区必须与台单施工带相同，且整个施工带落于实测可压区内。合法测量即使试套失败也有试套号，可以另录一次。
6. 台员在本台用通过的试套正式制作。成功后同台单、同请求号和同试套号复领原执。另一台及签发台均可停机。
7. 验收员提交同工单的一左一右两张完整首执。验收端向两台查询权威原件和冻结施工依据。结果按两纸宽之和减一次重叠宽签存，同组凭据重投使用原合页号。
8. 展阅员查询原交件。样例的纸宽是 100 和 120，按 A 重叠 5，成品宽 215 毫米。后续新版成品使用自己的合页号，旧号保留旧样式、宽度和两张原执。

## HTTP 合同

请求和响应都是 JSON。路径中的编号使用上一步返回值。`style` 在派单输入中是名称，在冻结快照和原执中包含名称、修订及尺寸。`side` 使用 `left` 或 `right`。

| 服务 | 方法与路径 | 输入与返回 |
| --- | --- | --- |
| 签发 | `POST /profiles` | `name`、`overlap`、`margin`。返回新修订，201。 |
| 签发 | `POST /editions` | `pages` 和 `profile_names`，格式见样例。返回 `edition_id` 及冻结规格，201。 |
| 签发 | `POST /proofs` | `edition_id`。返回 `proof_id`、逐页 `fits`、`available_styles` 及 `common_styles`，201。 |
| 签发 | `GET /proofs/{proof_id}` | 返回同一校样，200。 |
| 签发 | `POST /pair-orders` | `proof_id`、`style`。返回 `order_id` 和按侧索引的 `tickets`，201。 |
| 签发 | `POST /pair-orders/{order_id}/claim` | `side`。返回含 `claim_id`、`ticket`、`seal` 的领取原件，200。 |
| 签发 | `POST /pair-orders/{order_id}/void` | 空对象。返回 `void_id` 和 `order_id`，200。已作废的同单可复领作废记录。 |
| 台端 | `POST /bench/{side}/load` | `claim` 为完整领取原件。返回已装载的 `claim_id` 和 `ticket`，200。 |
| 台端 | `POST /bench/{side}/trial` | `claim_id`、`seam`、`press`。后两项为 `[起点,终点]`，满足 `0≤起点<终点≤W`。返回 `trial_id` 和 `passed`，201。 |
| 台端 | `POST /bench/{side}/make` | `ticket_id`、`trial_id`、`request_id`。返回含 `receipt_id` 的完整首执，200。 |
| 台端 | `GET /bench/{side}/receipts/{receipt_id}` | 返回 `receipt` 和 `loaded` 施工依据，200。 |
| 验收 | `POST /joins` | `order_id` 和两张完整原执组成的 `receipts` 数组，顺序任意。返回 `join_id`、`width`、`measurement`、`style` 和左右原执，200。 |
| 验收 | `GET /joins/{join_id}` | 读取签存快照，200。 |

规格、样式参数或试套区间无效时返回 422。资源未知时返回 404。样式无法派单、工单已作废、领用后请求作废、错台装载或试套、未有本单通过试套、改参重做、送验凭据欠缺或不符时返回 409。初次验收时权威台端若无法联络，返回 503，可用原凭据续办。已经签存的交件可直接复领。
