# Каркас редакционного контура «Самописца» — как подключить

Дата: 28.12.2026. Спека: improvements/spec-editorial-v1.md (на Диске: disk:/Чужой — Архив сайта/разработка/improvements/spec-editorial-v1.md).

## Состав каркаса

| Файл | Назначение |
|---|---|
| admin/index.html | интерфейс редакции (Decap CMS с CDN; noindex) |
| admin/config.yml | конфиг CMS: коллекции НОВОСТИ/ГАЛЕРЕЯ, media, editorial workflow |
| content/EDITORS.md | правила редакции (для помощников) |
| content/news/, content/gallery/ | данные — по одному JSON на запись (создаются CMS) |
| tools/render.py | валидация + рендер news.html / gallery.html + атрибуции + смоук |
| .github/workflows/build.yml | Action: валидация → рендер → коммит (index.html не трогает) |
| ATTRIBUTIONS.md | автогенерируемый список атрибуций |

## Порядок подключения (один раз)

1. Залить в репо (вместе с index.html = v1.23) все файлы каркаса с сохранением путей.
2. Зарегистрировать сайт в DecapBridge (decapbridge.com → Create a Site → указать репо Iaager/samopisets). DecapBridge выдаст блок backend/auth — вставить его в admin/config.yml вместо помеченного блока-заготовки (base_url, auth_endpoint, auth_token_endpoint).
3. Открыть /admin/ на сайте → войти своим Google-аккаунтом (владелец). Проверить: видны только НОВОСТИ и ГАЛЕРЕЯ, канона нет.
4. Создать тестовую новость → черновик → одобрить (merge) → Action соберёт news.html → на витрине появится /samopisets/news.html.
5. В index.html добавить ссылку «НОВОСТИ» в навигацию (разовая правка автора — при следующей сборке).
6. Пригласить 5 помощников через панель DecapBridge (по email; у них не нужны GitHub-аккаунты).

## Проверки после заливки

- /admin/ открывается, вход работает, коллекции только две.
- Черновик → одобрение → news.html обновился; картинка с атрибуцией в ATTRIBUTIONS.md.
- Плохой материал (без источника «реальная», SVG-картинка, файл >1 МБ) — Action НЕ пропускает (в проверках PR видно причину).
- Откат: revert коммита данных → Action пересобирает → витрина вернулась.
