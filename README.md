# 抱石馆改线动作覆盖排程

折桥抱石馆三人改线小组，负责六个墙区的线路轮换的纯后端工作流。领班每周用动作卡给线路上常见的六种动作录频数。单一标签忽略了复合动作，热门动作占满抽样名额，同一墙区容易在改线前留下盲区。向改线计划员交接每条线路的主题构成和分墙区覆盖复看次序，按可用复看名额分配多样化样线。

## 本机启动

```bash
cp .env.example .env
python3 -c 'import pathlib,secrets; p=pathlib.Path(".env"); s=p.read_text(); p.write_text(s.replace("replace-with-a-random-string-of-32-or-more-characters",secrets.token_hex(32))); p.chmod(0o600)'
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18298/healthz
curl --fail http://127.0.0.1:18298/api/workflow
```

直接访问 API 使用端口 19298，通过网关使用 18298，PostgreSQL 映射至 17798。所有对外端口绑定到回环地址。`/openapi.json` 提供请求与响应结构。Redis、PostgreSQL、API、后台作业和 Nginx 网关各自带健康检查。

首次启动会按 `SEED_DEMO=true` 准备 `foldbridge-route-moves-W48.csv` 的合成观测及三种角色。可在容器里执行 `docker compose exec -T backend python -m scripts.seed_demo` 重跑装载。密码 `Local-bouldering-2026!` 仅供本地演示。非演示部署应设置独立的 `JWT_SECRET` 和 `POSTGRES_PASSWORD`，禁用 `SEED_DEMO`，并按部署环境配置 TLS。手工清理使用 `docker compose down`。只有明确要清除本地数据时才加 `-v`。

| 用户 | 角色权限 |
|---|---|
| analyst | 导入观测、提交计算、浏览并下载已发布产物 |
| reviewer | 审核门槛、记录最终结论、读取审计、下载已发布产物 |
| reader | 查看观测、运行摘要和已发布产物 |

## 按班次交接

1. 分析员在 08:30 从 `POST /api/auth/login` 获得令牌。
2. 值班员通过 `GET /api/bouldering-route-movement-logs` 定位 `foldbridge-route-moves-W48.csv`。自有批次通过 `POST /api/bouldering-route-movement-logs` 以名称和 JSON 行导入。
3. 通过 `POST /api/runs` 提交 `dataset_id` 及可选 `parameters`。重复请求复用 `Idempotency-Key`。
4. 运行从 `queued` 进入 `running`，最终保存 `succeeded` 或 `failed`。使用 `GET /api/runs/{id}` 获取结果。该结果的 `handoff.review_ids` 列出待复核项。
5. 审核员检查 潜在狄利克雷分配 LDA 指标 `holdout_token_log_gain`。每面墙单列门槛 ≥ 0.06，低质量墙只能拒绝。
6. 审核员向 `PUT /api/runs/{id}/review` 写入 `approve` 或 `reject` 及说明。
7. 下游从 `GET /api/runs/{id}/release` 取带输入 SHA-256 的发布清单，并从同前缀的 `release.csv` 获取观测级或特征级交付。

登录请求样例

```bash
curl --fail http://127.0.0.1:18298/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"Local-bouldering-2026!"}'
```

后续请求需提供 `Authorization: Bearer <access_token>`。读接口使用 `limit`、`offset` 分页。数据名称在同一工程内唯一，重复上传相同内容返回同一批次 ID。

## 分墙复点

每面墙用**其他墙**的动作卡拟合主题，再用**本墙**计数判主题和混合；本墙留出动作算出的 `holdout_token_log_gain` 就是该墙的门槛。主题权重最高值低于 0.68 的线路记为混合。

- 审批通过后，凡达到门槛的墙，其混合线路各开一张复点单：`GET /api/runs/{id}/recount-tickets`。审核门槛仍是整跑放行：整份走查发布 `GET /api/runs/{id}/release` 要求所有墙都过门槛。
- 晚到的计数更正走 `POST /api/bouldering-route-movement-logs/{name}/corrections`，作为新修订入账并记录改动的线路与墙区。**未领**的复点单立即挂起，等新判定才开放领取；**已领**的按原依据（原修订与 SHA-256）做完并交回点数，只标记为过期以便对账。
- 新判定（对当前修订的新跑且获批）会取消旧的未完成复点单，只为仍混合且达门槛的墙重开复点单。晚回、针对已被取代修订的计算不再派单。
- 复点单：`POST /api/recount-tickets/{id}/claim` 领取（返回 `claim_token`），`POST /api/recount-tickets/{id}/return` 交回六种动作计数。`GET /api/recount-tickets/{id}` 回读单据、判定依据（墙增益、门槛、拟合输入哈希、来源修订与审核）和事件流水。
- 中断后续跑：每面墙的拟合按“其他墙动作卡”的内容哈希缓存在 `movement_fits`，进程重启后未改动的墙直接复用，只对受更正影响的墙重新拟合；本墙计数若改过仍会重判。作业中断时回收租约重新入队，沿用同一 `attempts` 语义。

## 容量约束交接

审批通过后，`GET /api/runs/{id}/release/movement-coverage-slots?capacity=5` 生成本班次计划。
容量接受 0–500 的整数。容量为 0 时交接项为空，同时保留本批的需求摘要。下游可用返回的输入 SHA-256 定位源批次。

上游为折桥馆路线观察员对六种动作的计数及下周下线标记。分析员在周三 09:00 录入 `foldbridge-route-moves-W48.csv` 对应的 JSON 观测，周四改线领班读取经审核的主题覆盖表。种子中每条路线来自六个模拟墙区之一，包括混合主题和即将下线的路线。

LDA 把一条路线的动作计数作为袋模型输入。批量变分推断学习主题内动作分布和每条线路的主题权重。固定种子抽取五分之一线路留出，每条留出线路再拆成用于推断主题的动作和用于评价的动作。留出指标是模型与训练动作频数基线在评价动作上的平均自然对数概率增益。动作计数总量少于四，或拟合动作种类少于主题数时，运行失败。最高主题权重低于 0.68 的线路进入人工读卡复核。分墙复点见上节：模型用其余墙拟合，本墙计数只用于判主题、算门槛和挑混合线路。

`capacity` 以路线复看档计。系统从即将下线且主题明确的路线里优先选择同墙区缺少后续样线的动作主题，每个墙区和主题组合最多选一条。保留路线的主题出现数用于排程。动作簿用于复看覆盖和为下一轮改线选取参考动作，场馆工作人员承担线路验收和安全判断。

验收可比较额度 0、4、18 下的复看表，核对同墙区主题组合的唯一性与每个候选的剩余样线数，另可上传动作总量不足四的观察以核对失败作业。

## 观测与算法

每行均需提供批次内唯一的 `id`。范围、参数默认值和错误由 `/api/workflow` 与 API 共同约束。

| 字段 | 输入范围 |
|---|---|
| `wall_sector` | 类别字符串 |
| `rollover_week` | 0–1 |
| `sidepull_moves` | 0–30 |
| `stem_moves` | 0–30 |
| `heelhook_moves` | 0–30 |
| `toehook_moves` | 0–30 |
| `mantle_moves` | 0–30 |
| `sloper_moves` | 0–30 |

调优字段为 `topic_count`。可查阅 `backend/src/domain/algorithm.py` 中的拟合、指标和导出字段。`fixture.py` 固定模拟数据随机种子，作业保存输入哈希及算法参数。演示数据用于验证代码和交接流程，门槛为该模拟团队的验收设置。

## 源码

- `backend/src/domain/` 定义观测、算法、复核门槛和样本。
- `backend/src/routes/`、`schemas/`、`services/`、`models/` 分别处理 HTTP、数据结构、业务和查询。
- `backend/src/worker.py` 执行后台任务。PostgreSQL 保存队列和领取租约，Redis 加速唤醒并执行请求配额。
- `backend/migrations/` 保存数据库约束。角色、作业状态及审核枚举同时见 `backend/src/enums.py`。

本地开发可在宿主机运行 Python 3.11。安装 `backend/requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后，在 `backend/` 执行 `uvicorn src.app:app` 及 `python -m src.worker`。也可以直接通过 Compose 验证完整工作流。

License: MIT
