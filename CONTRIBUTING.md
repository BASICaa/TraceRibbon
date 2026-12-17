# Contributing to TraceRibbon

Start with an issue and a small, synthetic example. For a vulnerability follow [SECURITY.md](SECURITY.md). Check [the roadmap](ROADMAP.md) before proposing a large change.

Branch from main and open a draft pull request linked to the issue. Keep one reviewable outcome per branch. Use a short commit subject such as `fix(canvas): preserve selection on refresh`. Describe the previous behavior, the expected result and the exact checks you ran.

Run the [development checks](README.md#development) on Windows. Use `python -I -B checks/preview.py` in a committed checkout to exercise packaging. The archive reflects HEAD, including committed changes only.

For a visible change, include a [review walkthrough](docs/REVIEW-EXAMPLE.md). A focused regression test works for internal changes. Share only synthetic data. Review both the exported HTML and any screenshots for private details.

Follow the [code of conduct](CODE_OF_CONDUCT.md) and [branch and release guide](docs/RELEASING.md).
