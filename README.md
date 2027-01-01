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
- Кнопка, подключённая к GPIO BCM; пример в `.env.example` использует GPIO 23.
- Доступ к API Proxmox и Telegram-бот для уведомлений.

Физические GPIO, I2C и OLED-тесты требуют устройства PiKVM. Модульные тесты используют моки и не обращаются к оборудованию или реальным API.

## Подключение

ПДГМ и ВДГМ — модули оптронной развязки для кнопок и индикаторов F_PANEL.

| Сигнал | GPIO BCM | Контакт разъёма | Модуль |
| --- | --- | --- | --- |
| `PWR_SW` | 17 | 11 | ПДГМ |
| `RST_SW` | 27 | 13 | ПДГМ |
| GND | — | 14 | ПДГМ |
| `PWR_LED` | 18 | 12 | ВДГМ |
| `HDD_LED` | 4 | 7 | ВДГМ |
| 3,3 В | — | 17 | ВДГМ |
| Кнопка дисплея | 23 | 16 | второй контакт кнопки на GND |

Эти же номера должны стоять в `/etc/kvmd/override.yaml`, а номер кнопки в `BUTTON_PIN` файла `.env`.

После подачи питания GPIO4 подтянут к 3,3 В, а GPIO18 к земле. Без настройки GPIO4 читается как единица, даже если индикатор не горит. Поэтому в `/boot/firmware/config.txt` нужна строка:

```ini
gpio=4,18=ip,pd
```

После изменения `config.txt` плату нужно перезагрузить. Проверить входы можно командой `pinctrl get 4,18`.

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
| Мониторинг | `POLL`, `DOWN_AFTER`, `BOOT_GRACE`, `KVMD_FAIL_ALERT`, `EVENTS_CSV` | Интервалы опроса, загрузки и определения недоступности, порог ошибок API PiKVM и файл для записи переходов между состояниями. |
| PiKVM | `KVMD_USER`, `KVMD_PASS`, `KVMD_SECRET`, `KVMD_CA_CERT` | Учётные данные API, Base32-секрет TOTP и CA-сертификат для HTTPS (необязательно). |
| Telegram | `TG_TOKEN`, `TG_CHAT_ID`, `TG_PROXY` | Токен бота, ID чата и необязательный HTTP(S)-прокси. |

Если для TLS не указан CA-сертификат, используется системное хранилище доверенных сертификатов. Проверка TLS включена; отключать её не следует. Для самоподписанных сертификатов укажите соответствующий CA-файл.

## Запуск

Для проверки запустите программы в отдельных терминалах:

```bash
source venv/bin/activate
python display.py
```

```bash
source venv/bin/activate
python health.py
```

Для постоянной работы установите службы systemd. Юниты рассчитаны на каталог `/root/pikvm-extension`:

```bash
sudo cp systemd/pikvm-display.service systemd/pikvm-health.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now pikvm-display pikvm-health
sudo journalctl -u pikvm-health -n 20 --no-pager
```

Каждый переход между состояниями сервера служба `pikvm-health` дописывает в `EVENTS_CSV` (по умолчанию `/var/log/kvm-events.csv`): время, прежнее и новое состояние, сколько секунд длилось прежнее.

Если Telegram недоступен, мониторинг продолжает работать, а сообщения ждут связи в очереди (до 100 штук). Каждая неудачная попытка отправки видна в журнале службы.

## Восстановление Wi-Fi

`scripts/wifi-guard.sh` раз в минуту проверяет шлюз командой `ping`. После второй и четвёртой неудачи подряд он заново поднимает подключение, после шестой перезапускает NetworkManager, после десятой перезагружает плату. Подряд допускается не больше трёх перезагрузок, дальше перезапускается только NetworkManager. При первом успешном ответе счётчики обнуляются.

```bash
sudo cp scripts/wifi-guard.default /etc/default/wifi-guard
sudo nano /etc/default/wifi-guard   # адрес шлюза и имя подключения
sudo install -m 755 scripts/wifi-guard.sh /usr/local/bin/
sudo cp systemd/wifi-guard.service systemd/wifi-guard.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now wifi-guard.timer
```

## Сбор статистики

`scripts/kvm-stats.sh` раз в 10 минут дописывает в `/var/log/kvm-stats.csv` температуру, память, загрузку процессора, уровень Wi-Fi, время ответа шлюза, состояние служб и число ошибок CH9329 в журнале. Адрес шлюза берётся из `/etc/default/wifi-guard`.

```bash
sudo install -m 755 scripts/kvm-stats.sh /usr/local/bin/
sudo cp systemd/kvm-stats.service systemd/kvm-stats.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now kvm-stats.timer
```

После установки патча CH9329 каждая отдельная ошибка по-прежнему попадает в журнал. Реже, раз в 30 секунд, пишутся только ошибки, которые идут подряд без единого успешного обмена. Поэтому `hid_checksum` и `hid_short` до и после патча можно сравнивать, пока связь с чипом не пропадает надолго.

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
- `systemd/` — службы и таймеры systemd.
- `scripts/` — `wifi-guard.sh`, `kvm-stats.sh` и образец их настроек.
- `tools/ch9329_bench.py` — проверка патча CH9329 на эмуляторе микросхемы.
- `tests/` — модульные тесты.
- `.env.example` — шаблон настроек без действительных секретов.

## Патч восстановления CH9329 для KVMD 3.291

В репозитории есть отдельный патч для исходников KVMD версии 3.291. Он меняет пять вещей:

- перед отправкой команды очищает входной буфер UART, поэтому опоздавший ответ не принимается за ответ на следующую команду;
- если на кадр клавиатуры не пришёл правильный ответ, отправляет его повторно, всего до трёх раз. Кадр содержит полное состояние клавиш, поэтому повтор не добавляет лишних нажатий;
- сокращает паузу после ошибки с 2 до 0,05 секунды;
- после трёх ошибок подряд отправляет CH9329 команду RESET, не чаще раза в 10 секунд;
- при непрерывной серии ошибок пишет в журнал не чаще раза в 30 секунд. Первая ошибка серии записывается сразу, а после успешного обмена счёт начинается заново.

События мыши не повторяются: относительное перемещение и прокрутка при повторе сработали бы дважды.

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

Если на устройстве уже стоит первая версия патча (коммит `f5323a2`), новая поверх неё не применится. Сначала снимите старую, потом установите новую:

```bash
git show f5323a2:patches/kvmd-3.291-ch9329-reset.patch | sudo patch -R -d "$KVMD_ROOT" -p1
sudo patch -d "$KVMD_ROOT" -p1 < patches/kvmd-3.291-ch9329-reset.patch
sudo systemctl restart kvmd
```

Для отката восстановите исходные файлы и перезапустите `kvmd`:

```bash
sudo cp -a /root/chip.py.v3.291.bak "$KVMD_ROOT/kvmd/plugins/hid/ch9329/chip.py"
sudo cp -a /root/ch9329-init.py.v3.291.bak "$KVMD_ROOT/kvmd/plugins/hid/ch9329/__init__.py"
sudo systemctl restart kvmd
```

Обновление KVMD может заменить изменённые файлы, поэтому после обновления патч потребуется проверить и применить заново. Исправление проверено на применимость к исходникам upstream-тега [v3.291](https://github.com/pikvm/kvmd/tree/v3.291).

### Проверка на эмуляторе

`tools/ch9329_bench.py` запускает настоящий плагин KVMD с эмулятором CH9329 на псевдотерминале и вносит одинаковые сбои: теряет команды, обрезает и искажает ответы. Нужен Linux и три пакета, сама плата не требуется:

```bash
git clone --depth 1 --branch v3.291 https://github.com/pikvm/kvmd /tmp/kvmd-orig
cp -r /tmp/kvmd-orig /tmp/kvmd-patched
patch -d /tmp/kvmd-patched -p1 < patches/kvmd-3.291-ch9329-reset.patch

python3 -m venv /tmp/bench && source /tmp/bench/bin/activate
python -m pip install aiofiles pyserial setproctitle
python tools/ch9329_bench.py --kvmd /tmp/kvmd-orig
python tools/ch9329_bench.py --kvmd /tmp/kvmd-patched
```

Результат за 120 секунд набора при сбое в 2 % обменов, разброс по трём прогонам (`--seed 1`, `2`, `3`):

| Показатель | Исходный плагин | С патчем |
| --- | --- | --- |
| HID недоступен, с | 54,4–79,3 | 3,3–7,1 |
| Клавиша удерживалась дольше 0,5 с, раз | 14–21 | 2–6 |
| Нажатий дошло из 478 | 469–472 | 478 |
| Одна потерянная команда отпускания | клавиша нажата больше 10 с | отпущена через 0,43 с |
| Зависшая микросхема | не восстановилась за 30 с | сброс через 1,3 с |

Обмен идёт в реальном времени, поэтому при повторном запуске с тем же `--seed` время недоступности может отличаться примерно на секунду, а число залипаний на одно-два.

Это проверка логики плагина. Частоту сбоев на реальной линии эмулятор не показывает, её собирает `kvm-stats.sh`.

## Безопасность

- Храните реальные токены, пароли и TOTP-секрет только в `.env`.
- Используйте для Proxmox API-токен с минимально необходимыми правами.
- Не отключайте проверку TLS; добавьте CA-сертификат в настройку, если он необходим.
- Перед отправкой изменений проверьте список подготовленных к коммиту файлов и убедитесь, что `.env`, сертификаты и архивы исключены из Git.
