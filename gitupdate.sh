#!/bin/bash

set -e

cd /config
git add .
git status

if git diff --cached --quiet; then
    echo "Новых изменений для коммита нет"
else
    diff_status=$?
    if [ "$diff_status" -ne 1 ]; then
        exit "$diff_status"
    fi
    git commit -m "$(date '+%d.%m.%Y_%H:%M:%S')"
fi

if git push origin master; then
    echo "Отправка на GitHub завершена"
else
    push_status=$?
    echo "Ошибка отправки на GitHub (код $push_status)" >&2
    exit "$push_status"
fi
