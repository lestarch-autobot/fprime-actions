# nasa/fprime-actions/checklist-setup

Installs [fprime-auto-checklist](https://github.com/LeStarch/fprime-auto-checklist)
at `tool-version` (default `main`, the latest; set a tag or commit to hold a
version) and, with `plugin: true`, builds its clang-tidy plugin, cached per
tool commit and LLVM version. The other `checklist-*` actions call it.
