# Диагностика MultiTransfer через GitHub Actions

Этот первый этап **только исследует страницу** MultiTransfer: он не отправляет переводы, не вводит личные данные и не нажимает кнопку перевода.

## Что делает

- Запускает Chromium и Playwright на GitHub-hosted runner.
- Открывает страницу перевода в Азербайджан.
- Сохраняет видимые поля формы, подписи, атрибуты элементов, родительскую DOM-структуру и доступные кнопки.
- Сохраняет скриншот.
- Загружает `diagnostics.json` и `multitransfer.png` как артефакт запуска GitHub Actions.

## Запуск

1. Создайте отдельный репозиторий GitHub `multitransfer-monitor`.
2. Для бесплатного использования GitHub-hosted runner без лимита минут стандартного runner репозиторий должен быть **Public**. Код инспектора не содержит секретов. Не добавляйте в репозиторий пароли, Firebase service-account JSON, FCM token или другие секреты.
3. Загрузите в корень репозитория `inspect_multitransfer.py`, `requirements.txt`, `README_RU.md` и папку `.github/workflows/` вместе с `inspect.yml`.
4. Откройте вкладку **Actions**. Если GitHub предложит включить Actions, включите.
5. Выберите **Inspect MultiTransfer page** → **Run workflow** → **Run workflow**.
6. Откройте завершившийся запуск, скачайте артефакт `multitransfer-inspection`.
7. Пришлите сюда `diagnostics.json` и `multitransfer.png`.

## Почему пока нет расписания

На этом этапе нужно точно определить реальные селекторы полей суммы RUB/AZN и выбранного способа оплаты. Страница рендерит форму через JavaScript; статический HTML не содержит полной формы. Не следует угадывать CSS-селекторы и запускать автоматический мониторинг до проверки DOM.

После анализа диагностики будет подготовлен отдельный монитор с интервалом GitHub Actions не чаще одного раза в 5 минут. GitHub предупреждает, что scheduled runs могут задерживаться при нагрузке. События schedule запускаются только из default branch. В публичных репозиториях стандартные GitHub-hosted runners бесплатны; в приватных репозиториях минуты расходуются из включённой квоты.

## Структура

```text
multitransfer-monitor/
├── .github/
│   └── workflows/
│       └── inspect.yml
├── output/
├── inspect_multitransfer.py
├── requirements.txt
└── README_RU.md
```
