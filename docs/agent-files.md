# 验证文件登记

| 项目相对路径 | 类别与用途 | 运行或查看 | 保留条件 |
|---|---|---|---|
| `tests/test_task_receipt.test.mjs` | 长期测试，受理、重复和隔离示例 | `node --test tests/test_task_receipt.test.mjs` | 接收协议变更一起更新；真实测试覆盖后评估替代 |
| `tests/test_work_index.test.mjs` | 长期测试，任务依赖、验收状态及页面输出 | `node --test tests/test_work_index.test.mjs` | 随进度工具保留 |
| `tests/test_markdown_structure.test.mjs` | 长期测试，标题锚点、表格列数、代码围栏和归档边界 | `node --test tests/test_markdown_structure.test.mjs` | 随文档检查规则保留 |
| `tests/test_theme_palette.test.mjs` | 长期测试，明暗对比、中性灰阶、单强调色、标志母版路径及本机工具一致性 | `node --test tests/test_theme_palette.test.mjs` | 随设计规范保留 |
| `contracts/submit.json` | 接口草案及内嵌虚构请求，不是用户导出 | 由接收协议测试读取 | 版本兼容窗口内保留 |
| `tools/site/verify-stage.sh` | 本机维护的发布前运维工具，不随工程分发 | 按本机北京服务器发布记录，在隔离暂存目录校验包和路由 | 与站点生成器和发布配置同步保留 |
| `output/tankei-site/` | 本机静态交付包、文件校验清单和配置，不纳入 Git | `SHA256SUMS` 对照发布记录；仅允许发布清单中的页面和标志 | 当前发布留作复核；重新生成前保留需要回退的版本 |
| `archive/checks/tmp_tagmap_mobile_20261220_004302.png` | 本机历史截图，原 `output/playwright/` 证据 | 本机查看 | 旧工具验收或替代证据确认前保留 |
| `archive/preview-20261217/` | 只读预览基线，含旧测试、截图和构建材料 | `python -B archive/preview-20261217/verify.py` | 按原 `FILES.tsv`、`SHA256SUMS.txt` 整体管理，不批量改名或清理 |

`docs/work/index.html` 是正式生成物，`docs/work/reference.local.md` 是本地生成的参考索引。一次性重建副本已清理，不作为长期测试保留。
