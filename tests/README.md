# 程序测试

从仓库根目录使用已安装依赖的 Python 运行：

```text
python -m unittest discover -s tests -v
```

单独运行相关测试时使用 `python -m unittest discover -s tests -p test_display_stability.py -v`，按实际文件名替换。测试不进入分发 ZIP，最终还需使用 `.local/package_release.py` 验收独立解压后的运行环境。

| 检查范围 | 相关文件 |
|---|---|
| 任务、固定字段、校验和批量导出 | test_report_template.py、test_release_v1.py、test_ten_metrics.py |
| 正文与独立调研过程、引用及隐私 | test_report_process.py、test_report_layout.py、test_output_rules.py |
| 金额、人数、国家名单、口径与展示结构 | test_display_presentation.py、test_reading_metrics.py、test_reader_copy.py、test_display_stability.py |
| 调研过程页面交互 | test_process_navigation.py（需要本机可用的 Node.js） |

`html_dom.py` 提供通用 HTML 解析，`html_assertions.py` 提供指标断言；辅助工具不依赖具体测试用例。合成数据仅用于程序合同与边界检查，不作为公司事实。

通过这些测试不等于研究事实正确、Agent 评测通过或浏览器视觉验收完成。实际页面的字号、换行、对齐、溢出及移动端效果仍需浏览器检查；真实问题复现材料与临时检查保存在 `.local/`，不混入运行包。现有测试不替代后续单独建立的研究质量测试集。
