# Дашборды Dinext

## Работа с дашбордом

На страницах Dinext, Settings и Information Security откройте меню «Приборная панель» (Dashboard) в верхней панели Desk. Команда «Настроить для себя» открывает вашу раскладку. «Добавить виджет» показывает типы, доступные карточки, действия и сохранённые варианты. Каталог можно отфильтровать по приложению, категории или тексту.

- Выберите «Настроить», укажите источник и оформление, затем добавьте виджет. У готовых вариантов есть предпросмотр.
- Перетащите виджет за левый маркер. За нижний угол можно изменить размер. С клавиатуры используйте стрелки на маркере или Shift и стрелки для изменения размера. В диалоге редактирования можно задать размеры, позицию и раздел.
- Создайте раздел и задайте число колонок. Кнопка внутри раздела добавляет виджет сразу в него. При удалении раздела удаляются и его виджеты.
- Кнопка со звездой сохраняет вариант в каталог. Сохранение варианта действует сразу. Раскладку страницы нужно сохранить отдельно. Изменения связанного варианта распространяются на экземпляры за исключением полей, изменённых в конкретном экземпляре.
- Нажмите «Сохранить» или «Отменить». Унаследованный виджет можно сбросить отдельно. «Сбросить раскладку» возвращает и скрытые элементы. Сохраните сброс для его применения.

Для новой страницы выберите «Создать дашборд». Можно начать с пустой страницы или скопировать доступное содержимое текущей. Копия сохраняет ссылки на исходные карточки и варианты. При отзыве доступа к источнику его содержимое перестанет отображаться.

Для подключения другой страницы откройте её и выберите «Подключить дашборд». Для общих страниц это делает Workspace Manager, для личных — владелец. Отключение возвращает штатный редактор и сохраняет раскладки. Роли, видимость, иконка, модуль, порядок и иерархия принадлежат Workspace. Доступ к отдельным объектам проверяется дополнительно при каждом открытии.

Workspace Manager может создать общую страницу, указать роли в «Настройках рабочего места», выбрать «Изменить общую страницу» и публиковать варианты с ограничением по ролям. Менять личный вид общей страницы можно без права записи в неё.

## Подключение приложений

Объявите поставщика в `hooks.py` своего приложения. Используйте стабильные идентификаторы с префиксом приложения. Значения `priority` обрабатываются по возрастанию, затем по пути функции. Одинаковые имена типов, вариантов и страниц считаются ошибкой. Для изменения существующей страницы используйте `patches`.

```python
dinext_dashboard_providers = ["example.dashboard.provide"]
```

В `example/dashboard.py` опишите страницу и виджеты. Ключ `workspace` задаёт начальные значения только при создании отсутствующего Workspace во время миграции. Укажите существующий модуль и установленные роли. Для готового Workspace достаточно имени в `pages`.

```python
import frappe
from frappe import _


def provide():
    return {
        "priority": 20,
        "types": {
            "example.summary": {
                "label": _("Task summary"),
                "app": "example",
                "asset": "/assets/example/js/task_summary.js",
                "fields": [{"fieldname": "count", "fieldtype": "Int", "label": _("Limit"), "default": 3}],
                "load": "example.dashboard.summary",
            }
        },
        "presets": {
            "example.tasks": {
                "title": _("Current tasks"),
                "app": "example",
                "definition": {"kind": "example.summary", "options": '{"count":3}'},
            },
        },
        "pages": {
            "Team overview": {
                "workspace": {"icon": "users", "module": "Example", "roles": [{"role": "Desk User"}]},
                "widgets": [
                    {"id": "example.header", "kind": "header", "title": _("Tasks"), "w": 12},
                    {"id": "example.mine", "preset": "example.tasks", "w": 6},
                ],
            }
        },
        "patches": [
            {"page": "Dinext", "action": "add", "id": "example.tasks",
             "values": {"preset": "example.tasks", "w": 6}},
            {"page": "Team overview", "action": "update", "id": "example.header",
             "values": {"accent": "blue"}},
            {"page": "Team overview", "action": "move", "id": "example.mine",
             "values": {"x": 0, "y": 3}},
        ],
    }


def summary(workspace, options):
    if not frappe.has_permission("Task", "read"):
        return None
    limit = min(10, max(1, frappe.utils.cint(options.get("count"))))
    return {"tasks": frappe.get_list("Task", fields=["subject"], limit_page_length=limit)}
```

В `example/public/js/task_summary.js` зарегистрируйте отображение типа. Внешние обработчики и наблюдатели должны освобождаться при удалении экземпляра.

```js
dinext_common.dashboard.register("example.summary", {
    mount(element, widget) {
        const list = document.createElement("ul");
        element.append(list);
        return {
            refresh(data) {
                list.replaceChildren(...data.tasks.map((task) => {
                    const item = document.createElement("li");
                    item.textContent = task.subject;
                    return item;
                }));
            },
            resize(bounds) {
                list.classList.toggle("small", bounds.width < 320);
            },
            destroy() {
                list.remove();
            },
        };
    },
});
```

Поставщик получает пользовательские параметры в `options`. Проверяйте каждое значение, права на объект и записи. Возврат `None` исключает элемент из выдачи. Тип и вариант могут указывать `roles` со списком имён ролей. Для удаления виджета используйте операцию `remove` с именем страницы и идентификатором. Стабильные идентификаторы доступны в ответе `dinext_common.dinext_dashboard.api.get_dashboard`.

Встроенные типы — `number_card`, `chart`, `shortcut`, `card`, `quick_list`, `onboarding`, `custom_block`, `header`, `paragraph`, `spacer`, `section`, `navigation`, `create`, `recent`, `frequent`, `attention`, `assigned` и `liked`. Для источника используйте `target`, для маршрута укажите также `target_type`. Карточка ссылок принимает строки вида `DocType|Task|Задачи` в `links`. Фильтры задаются в `filters` как JSON-массив условий FilterGroup. Геометрия задаётся в колонках и строках с нулевой начальной координатой. На верхнем уровне 12 колонок, в разделе число колонок задаёт `columns`. Поле `parent` содержит идентификатор раздела.

## Хранение и обновление

Штатный Workspace хранит исходные блоки. `Dinext Dashboard Layout` хранит изменения по идентификатору, включая геометрию и скрытие. Общая запись использует область `*`, отдельная запись пользователя содержит его правки. На личной странице базовая раскладка принадлежит владельцу. В `Dinext Widget Preset` хранятся общие и личные варианты. Клиент передаёт изменённые поля и версию. Сервер проверяет доступ и отклоняет устаревшие изменения. Удаление страницы удаляет связанные раскладки.

Для ранее зарегистрированных пунктов продолжают действовать `register_hub_items`, `register_hub_sections`, `register_hub_doctype_items` и `dinext_hub_target_access`. Чтобы привязать именованный каталог, задайте поле `catalog` в описании страницы. При явном подключении Workspace поддерживается одноимённая запись Dinext Workspace Settings.

Для обновления установите зависимости приложения по `yarn.lock`, выполните `bench build --app dinext_common`, `bench --site <site> migrate` и `bench --site <site> clear-cache`. Миграция удаляет штатные блоки Hub после отвязки и проверки оставшихся ссылок. Проверьте клиентские HTML-блоки с собственными скриптами и ссылками на старый рендерер при обновлении.

Для проверки запустите `yarn test:dashboard`, серверный модуль `dinext_common.dinext_dashboard.tests.test_dashboard` и Cypress-сценарии `dinext_dashboard.js` и `workspace_hub_access.js`.
