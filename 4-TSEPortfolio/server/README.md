# server/ — نسخه‌ی عملی و اجرای خودکار روی سرور لینوکس

<div dir="rtl">

## این پوشه چه دارد؟

| فایل | کار |
|---|---|
| `parliament_live.ipynb` | **نوت‌بوک عملی:** نقشه‌ی پول، حکم مجلس خواص، انتخاب‌های مجلس عوام، و در آخر «امروز دقیقاً چه کنم» (جدول سفارش‌های خرید و فروش). دفتر رسمی تصمیم‌ها را هم همین نگه می‌دارد. |
| `daily.sh` | هر روز معاملاتی: به‌روزرسانی همه‌ی داده‌ها، دیده‌بان ریسک (پیام بله اگر چیزی عوض شد)، push به گیت‌هاب |
| `weekly.sh` | چهارشنبه عصر: همه‌ی کارهای روزانه، فاندامنتال‌ها، اجرای نوت‌بوک عملی، خلاصه به بله، push |
| `monthly.sh` | اولین پنج‌شنبه‌ی هر ماه: به‌روزرسانی فهرست نمادها و اجرای دوباره‌ی دو نوت‌بوک تحقیقاتی روی داده‌ی تازه |
| `push.sh` | داده‌ها، گزارش‌ها و دفتر تصمیم‌ها را به گیت‌هاب می‌فرستد |
| `notify.py` | نتیجه‌ی نوت‌بوک عملی را به بله، تلگرام یا ایمیل می‌فرستد |
| `setup.sh` | راه‌اندازی یک‌باره‌ی سرور |
| `crontab.txt` | زمان‌بندی آماده برای cron |
| `logs/` | گزارش هر اجرا (به گیت‌هاب نمی‌رود) |

نتیجه‌ی هر اجرای هفتگی در `reports/parliament_live.html` ذخیره می‌شود و خلاصه‌اش به بله می‌رسد. نتیجه‌ی تحقیق ماهانه در `reports/research_parliament.html` و `reports/research_analysis.html` است.

## قبل از شروع: سرور باید در ایران باشد

سایت بورس (TSETMC) فقط به IP ایران جواب می‌دهد. پس سرور باید از یک ارائه‌دهنده‌ی ایرانی باشد. حداقل مشخصات:

| منبع | حداقل |
|---|---|
| سیستم‌عامل | Ubuntu 22.04 یا 24.04 |
| پردازنده | ۲ هسته |
| حافظه | ۴ گیگابایت |
| دیسک | ۲۰ گیگابایت |

سرور باید به `github.com` و `pypi.org` هم دسترسی داشته باشد. بیشتر سرورهای ایرانی دارند؛ اگر نداشت، باید از پروکسی استفاده کرد.

## راه‌اندازی، قدم به قدم

### ۱. وصل شدن به سرور
در Terminal مک:
```bash
ssh root@IP_SERVER
```

### ۲. کلید گیت‌هاب برای سرور
سرور باید بتواند به ریپو push کند. امن‌ترین راه، یک «Deploy key» است که فقط به همین یک ریپو دسترسی دارد:
```bash
ssh-keygen -t ed25519 -C "tse-server" -f ~/.ssh/id_ed25519 -N ""
cat ~/.ssh/id_ed25519.pub
```
متنی که چاپ شد را کپی کن. در گیت‌هاب برو به ریپوی `Gold3nMind` → **Settings** → **Deploy keys** → **Add deploy key**، متن را بچسبان و تیک **Allow write access** را بزن.

بعد ریپو را روی سرور بگیر:
```bash
cd ~
git clone git@github.com:houmanhaghi/Gold3nMind.git
cd ~/Gold3nMind
git config user.name "tse-server"
git config user.email "tse-server@users.noreply.github.com"
```

### ۳. نصب
```bash
cd ~/Gold3nMind/4-TSEPortfolio
bash server/setup.sh
sudo timedatectl set-timezone Asia/Tehran
```

### ۴. ربات بله
```bash
cp bot/alerts.example.json bot/alerts.json
nano bot/alerts.json          # توکن و chat_id را بنویس؛ Ctrl+O و Enter برای ذخیره، Ctrl+X برای خروج
source .venv/bin/activate
python3 bot/alerts.py "سلام از سرور"
```

### ۵. اولین اجرا
سرور هنوز فایل‌های خام قیمت (`data/raw/`) را ندارد و بار اول همه را دانلود می‌کند: حدود ۱ تا ۲ ساعت و تا ۱ گیگابایت. برای اینکه این دانلود تکرار نشود، می‌توانی فایل‌های خام را از مک به سرور کپی کنی. این دستور را **روی مک** بزن، از پوشه‌ی `4-TSEPortfolio`:
```bash
scp -r data/raw data/raw_flows data/raw_bonds root@IP_SERVER:~/Gold3nMind/4-TSEPortfolio/data/
```
بعد روی سرور:
```bash
cd ~/Gold3nMind/4-TSEPortfolio
bash server/daily.sh
tail -n 30 server/logs/*-daily.log
bash server/weekly.sh
tail -n 40 server/logs/*-weekly.log
```
اگر آخر گزارش `pushed:` آمد و پیام به بله رسید، همه‌چیز آماده است.

### ۶. زمان‌بندی خودکار
```bash
crontab -e
```
سه خط فایل `server/crontab.txt` را بچسبان و `/home/USER/Gold3nMind` را با مسیر واقعی عوض کن. اگر با کاربر root وصل شده‌ای، مسیر `/root/Gold3nMind` است.

| زمان | چه اجرا می‌شود |
|---|---|
| شنبه تا چهارشنبه، ۱۲:۵۰ | `daily.sh` |
| چهارشنبه، ۱۸:۳۰ | `weekly.sh` |
| اولین پنج‌شنبه‌ی ماه، ۹:۰۰ | `monthly.sh` |

## گزارش‌ها و پیام‌ها

| کِی | پیام بله | فایل گزارش |
|---|---|---|
| هر روز معاملاتی، حدود ۱۳ | حکم مجلس خواص، دماسنج، هشدارهای دارایی‌ها | `risk_report.html` |
| چهارشنبه عصر | سفارش‌های پارلمان | `parliament_live.html` |
| اولین پنج‌شنبه‌ی ماه | — | `research_parliament.html` و `research_analysis.html` |
| ۸:۴۵ صبحِ روزی که کاری داری | یادآوری کارهای امروز | — |
| هر وقت اجرایی خطا بدهد | «PROBLEM in the ... run» | فایل گزارش اجرا (log) |

## ربات: ثبت خرید و فروش

ربات پیام‌های تو را می‌خواند، `symbols.csv` را به‌روز می‌کند، معامله را در `data/trades.csv` ثبت می‌کند و هر دو را به گیت‌هاب می‌فرستد. فقط به چت خودت (همان `chat_id` در `bot/alerts.json`) جواب می‌دهد.

نصب، یک بار روی سرور:
```bash
cd ~/Gold3nMind/4-TSEPortfolio
cp server/tse-bot.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now tse-bot
systemctl status tse-bot --no-pager
```

| پیام به ربات | کار |
|---|---|
| `/buy شتاب 1000 25400` یا `خریدم شتاب` | ثبت خرید (تعداد و قیمت اختیاری است) |
| `/sell نیرو` یا `فروختم نیرو` | ثبت فروش |
| `/buy شتاب نیرو رایا` | چند نماد با هم |
| `/holdings` | دارایی‌های فعلی |
| `/orders` | آخرین سفارش‌های پارلمان |
| `/report` | آخرین گزارش‌ها به‌صورت فایل |

از وقتی ربات راه افتاد، `symbols.csv` را روی مک دستی عوض نکن، یا قبلش حتماً `git pull` بزن.

## بعد از راه‌اندازی: کار تو

| کِی | چه کار |
|---|---|
| هر روز | پیام بله را بخوان؛ اگر مجلس خواص گفت OUT، پول بورسی را به دلار ببر |
| چهارشنبه شب | پیام هفتگی بله را بخوان. اگر «FULL REVIEW» بود، سفارش‌ها را از شنبه انجام بده. اگر «QUICK CHECK» بود، فقط هشدارها را عمل کن. با سبک پیش‌فرض (`COMMONS_STYLE = "weekly"`) هر هفته FULL REVIEW است |
| بعد از هر خرید و فروش | روی مک در `symbols.csv` برای دارایی‌های خریده `mine=1` و برای فروخته `mine=0` بگذار و push کن؛ سرور قبل از هر اجرا pull می‌کند |
| شروع از صفر | در `symbols.csv` همه‌ی ردیف‌ها را `mine=0` کن (بهتر از پاک کردن ردیف‌هاست، چون کد لاتین هر نماد ثابت می‌ماند). فایلی که فقط خط عنوان `symbol,code,kind,sector,mine` را دارد هم کار می‌کند |
| هر وقت خواستی | `reports/parliament_live.html` را باز کن، یا نوت‌بوک عملی را در Colab اجرا کن |

**مهم:** از وقتی سرور راه افتاد، دیگر روی مک داده دانلود و push نکن؛ فقط قبل از هر کاری `git pull` بزن. وگرنه دو نسخه‌ی داده با هم تداخل می‌کنند.

نوت‌بوک عملی در Colab:
https://colab.research.google.com/github/houmanhaghi/Gold3nMind/blob/main/4-TSEPortfolio/server/parliament_live.ipynb

## اگر مشکلی پیش آمد

| نشانه در `server/logs/` | علت و راه حل |
|---|---|
| `ConnectTimeout` یا `Nothing downloaded` | سرور IP ایران ندارد یا سایت بورس در دسترس نیست |
| `PUSH FAILED` | کلید گیت‌هاب (قدم ۲) درست اضافه نشده، یا تیک write access را نزده‌ای |
| `another run is in progress` | اجرای قبلی هنوز تمام نشده؛ مشکلی نیست |
| پیامی به بله نمی‌رسد | `python3 bot/alerts.py "test"` را روی سرور بزن و خطایش را ببین |

</div>
