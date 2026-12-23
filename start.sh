#!/bin/sh
# Mac / Linux: 初回は必要なものを入れてから、アプリを開く
cd "$(dirname "$0")" || exit 1
if [ ! -f .venv/ready ]; then
  echo "初めての準備をしています。数分かかります。"
  python3 -m venv .venv && .venv/bin/python -m pip install -q -e . || {
    echo "準備に失敗しました。Python 3.10 以上が入っているか確かめてください。"
    exit 1
  }
  .venv/bin/python -m misete setup || echo "録画用ブラウザを入れられませんでした。Chrome があればそれを使います。入れ直すには: .venv/bin/misete setup"
  touch .venv/ready
fi
exec .venv/bin/python -m misete "$@"
