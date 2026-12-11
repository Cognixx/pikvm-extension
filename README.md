# PiKVM Extension

Набор Python-служб для отображения состояния PiKVM и узла Proxmox на OLED-дисплее, а также для отправки уведомлений о состоянии хоста в Telegram.

## Возможности

- Отображение системных показателей PiKVM на OLED SSD1306.
- Переключение между страницами PiKVM и Proxmox.
- Включение дисплея кнопкой с автоматическим выключением по таймеру.
- Проверка питания через локальный API PiKVM с аутентификацией TOTP.
- Мониторинг Proxmox и уведомления Telegram при изменении состояния хоста.
- Проверка TLS-сертификатов для запросов к PiKVM и Proxmox.

## Требования

- PiKVM с доступом к GPIO и I2C.
- Python 3.10 или новее; целевая среда проекта — Python 3.11.
- OLED-дисплей SSD1306 128×64 на I2C, адрес `0x3C`.
- Кнопка, подключённая к GPIO BCM; пример в `.env.example` использует GPIO 17.
- Доступ к API Proxmox и Telegram-бот для уведомлений.

Физические GPIO, I2C и OLED-тесты требуют устройства PiKVM. Модульные тесты используют моки и не обращаются к оборудованию или реальным API.

## Установка

Перейдите в каталог проекта и создайте виртуальное окружение:

```bash
cd /root/pikvm-extension
python3 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Создайте локальный файл конфигурации и ограничьте доступ к нему:

```bash
cp .env.example .env
chmod 600 .env
```

Заполните `.env` своими настройками. Не публикуйте его и не добавляйте в Git.

## Настройка

Переменные и пояснения приведены в `.env.example`. Перед запуском замените все значения `replace-with-...` и `/path/to/...`.

| Группа | Переменные | Назначение |
| --- | --- | --- |
| Proxmox | `API_URL`, `API_TOKEN`, `CA_CERT`, `NODE` | Адрес API, токен в формате `PVEAPIToken=пользователь@realm!имя_токена=секрет`, CA-сертификат (необязательно) и имя узла. |
| Дисплей | `BUTTON_PIN`, `ON_SECONDS`, `PAGE_SECONDS` | Номер GPIO BCM кнопки, время работы дисплея после нажатия и интервал переключения страниц. |
| Мониторинг | `POLL`, `DOWN_AFTER`, `BOOT_GRACE`, `KVMD_FAIL_ALERT` | Интервалы опроса, загрузки и определения недоступности, а также порог ошибок API PiKVM. |
| PiKVM | `KVMD_USER`, `KVMD_PASS`, `KVMD_SECRET`, `KVMD_CA_CERT` | Учётные данные API, Base32-секрет TOTP и CA-сертификат для HTTPS (необязательно). |
| Telegram | `TG_TOKEN`, `TG_CHAT_ID`, `TG_PROXY` | Токен бота, ID чата и необязательный HTTP(S)-прокси. |

Если для TLS не указан CA-сертификат, используется системное хранилище доверенных сертификатов. Проверка TLS включена; отключать её не следует. Для самоподписанных сертификатов укажите соответствующий CA-файл.

## Запуск

Запустите программы в отдельных терминалах или настройте для них systemd-службы:

```bash
source venv/bin/activate
python display.py
```

```bash
source venv/bin/activate
python health.py
```

Файлы systemd-служб в репозитории не предусмотрены. Для постоянной работы настройте их отдельно, указав каталог проекта как рабочий каталог, чтобы приложения могли загрузить `.env`.

## Тесты

Из корневого каталога проекта выполните:

```bash
python -B -m unittest discover -s tests -v
```

## Зависимости и фиксация версий

`requirements.txt` содержит зафиксированные версии пакетов из рабочего окружения PiKVM на Python 3.11, включая транзитивные зависимости. При обновлении зависимостей используйте целевое окружение PiKVM, а не Windows или глобальную установку Python.

Для обновления списка после изменения зависимостей активируйте чистое виртуальное окружение, установите и проверьте пакеты, затем сохраните полный снимок:

```bash
source venv/bin/activate
python -m pip install -r requirements.txt
python -B -m unittest discover -s tests -v
python -m pip freeze > requirements.txt
```

`pip freeze` запишет точные версии установленных пакетов. Запускайте его только в чистом окружении проекта: иначе в файл могут попасть посторонние зависимости. Пакет `dotenv` из вывода окружения не включён, поскольку код использует `python-dotenv`.

После изменения `requirements.txt` проверьте установку из нового окружения:

```bash
python3 -m venv /tmp/pikvm-check
source /tmp/pikvm-check/bin/activate
python -m pip install -r requirements.txt
python -B -m unittest discover -s tests -v
```

## Структура проекта

- `display.py` — OLED-дисплей, кнопка и системные показатели.
- `health.py` — мониторинг состояния хоста и уведомления Telegram.
- `hoststate.py` — запрос состояния питания PiKVM и TOTP-аутентификация.
- `proxmox.py` — запросы к API Proxmox.
- `http_client.py` — общий HTTP-клиент для JSON API.
- `patches/kvmd-3.291-ch9329-reset.patch` — патч восстановления CH9329 для KVMD 3.291.
- `tests/` — модульные тесты.
- `.env.example` — шаблон настроек без действительных секретов.

## Патч восстановления CH9329 для KVMD 3.291

В репозитории есть отдельный патч для исходников KVMD версии 3.291. Он очищает входной буфер UART перед отправкой команды, после трёх ошибок ответа подряд отправляет CH9329 команду RESET (не чаще раза в 10 секунд) и заменяет двухсекундную паузу после ошибки на 0,3 секунды. Ошибки ответа и сообщения о RESET записываются в журнал не чаще раза в 30 секунд для каждого типа; первая ошибка в каждом периоде записывается сразу. Счётчик ошибок сбрасывается после успешного обмена или переподключения к чипу.

Патч изменяет файлы установленного KVMD, а не это расширение. Перед применением убедитесь, что версия KVMD — именно 3.291, и сохраните оригинальные файлы. Сначала найдите путь установленного модуля:

```bash
python -c 'import kvmd.plugins.hid.ch9329.chip as chip; print(chip.__file__)'
```

Для образа PiKVM стандартный модуль находится в `/usr/lib/python3/dist-packages/kvmd/plugins/hid/ch9329/chip.py`. Подставьте фактический корень, содержащий каталог `kvmd`, в команды ниже:

```bash
KVMD_ROOT=/usr/lib/python3/dist-packages
sudo cp -a "$KVMD_ROOT/kvmd/plugins/hid/ch9329/chip.py" /root/chip.py.v3.291.bak
sudo cp -a "$KVMD_ROOT/kvmd/plugins/hid/ch9329/__init__.py" /root/ch9329-init.py.v3.291.bak
sudo patch --dry-run -d "$KVMD_ROOT" -p1 < patches/kvmd-3.291-ch9329-reset.patch
```

Если dry-run завершился без ошибок, примените тот же патч без `--dry-run` и перезапустите KVMD:

```bash
sudo patch -d "$KVMD_ROOT" -p1 < patches/kvmd-3.291-ch9329-reset.patch
sudo systemctl restart kvmd
sudo journalctl -u kvmd -n 50 --no-pager
```

Для отката восстановите исходные файлы и перезапустите `kvmd`:

```bash
sudo cp -a /root/chip.py.v3.291.bak "$KVMD_ROOT/kvmd/plugins/hid/ch9329/chip.py"
sudo cp -a /root/ch9329-init.py.v3.291.bak "$KVMD_ROOT/kvmd/plugins/hid/ch9329/__init__.py"
sudo systemctl restart kvmd
```

Обновление KVMD может заменить изменённые файлы, поэтому после обновления патч потребуется проверить и применить заново. Исправление проверено на применимость к исходникам upstream-тега [v3.291](https://github.com/pikvm/kvmd/tree/v3.291).

## Безопасность

- Храните реальные токены, пароли и TOTP-секрет только в `.env`.
- Используйте для Proxmox API-токен с минимально необходимыми правами.
- Не отключайте проверку TLS; добавьте CA-сертификат в настройку, если он необходим.
- Перед отправкой изменений проверьте список подготовленных к коммиту файлов и убедитесь, что `.env`, сертификаты и архивы исключены из Git.
