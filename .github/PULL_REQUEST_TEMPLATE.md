## 改动说明

<!-- 简要说明改了什么、为什么改。关联 issue：Closes #... -->

## 自查清单

- [ ] `pytest -q` 通过
- [ ] `ruff check src tests eval scripts` 通过
- [ ] 改了前端时 `npm run type-check && npm run test` 通过
- [ ] 改了 Dockerfile / docker-compose.yml / README 部署步骤时，已本地运行 `docker compose up -d --build --wait` 并验证 Web 控制台与 `docker compose run --rm kblint check --source /demo/dirty-kb --fail-on never`
- [ ] 改了规则或评测集时，已运行 `python eval/run_rules_eval.py` 并更新 `eval/results/rules.json` 与 README 中的实测数据
- [ ] 提交内容已脱敏，不含真实敏感信息 / 未脱敏原文
- [ ] 已关联相关 issue
