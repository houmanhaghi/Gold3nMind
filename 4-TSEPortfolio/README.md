# 4-TSEPortfolio — تحلیل سبد بورس تهران

<div dir="rtl">

سود، ریسک، همبستگی و «بیمه»ی صندوق‌ها و سهم‌های بورس تهران. هدف: سبدی که هم رشد خوبی داشته باشد و هم با یک اتفاق همه‌اش با هم سقوط نکند.

## فایل‌ها

| فایل | کار |
|---|---|
| `symbols.csv` | سبد خودت (`mine=1`) و چند دارایی برای مقایسه |
| `build_universe.py` | لیست همه‌ی سهم‌ها و صندوق‌های بورسی را در `universe.csv` می‌سازد |
| `fetch_data.py` | قیمت روزانه را از TSETMC می‌گیرد و در `data/` ذخیره می‌کند |
| `fetch_macro.py` | دلار آزاد، طلای ۱۸، سکه و انس را از tgju می‌گیرد و در `data/macro.csv` ذخیره می‌کند |
| `probe.py` | همه‌ی منابع داده را تست می‌کند و `probe_report.txt` می‌سازد (برای عیب‌یابی) |
| `analysis.ipynb` | تحلیل‌ها (در Google Colab) |
| `tse_common.py` | توابع مشترک (تاریخ شمسی، اتصال به سرورها) |

## چرا دو مرحله؟

TSETMC و tgju به IPهای خارج از ایران جواب نمی‌دهند، ولی Colab خارج از ایران اجرا می‌شود. پس دانلود روی لپ‌تاپ انجام می‌شود (با VPN خاموش) و تحلیل در Colab، که فایل‌ها را از همین ریپو می‌خواند.

## اجرا: ترتیب دستورات

همه‌ی دستورها در PowerShell و از داخل پوشه‌ی `4-TSEPortfolio` اجرا می‌شوند.

### مرحله‌ی ۰: آماده‌سازی (فقط یک بار)

```powershell
cd C:\Users\h00man\Tcons\GoldenMind\Gold3nMind\4-TSEPortfolio
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python fetch_data.py -h
```

خروجی دستور آخر باید `--list` و `--history` را نشان دهد. اگر نشان نداد، فایل‌های قدیمی هنوز در پوشه هستند.

اگر PowerShell خطای «running scripts is disabled» داد، یک بار این را بزن و دوباره venv را فعال کن:
```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

### مرحله‌ی ۱: دانلود دیتا (VPN خاموش)

```powershell
python probe.py           # اختیاری: سالم بودن منابع را چک می‌کند
python fetch_data.py      # قیمت سبد خودت (حدود ۱۰ مگ)
python fetch_macro.py     # دلار، طلا، سکه و انس
```

**برای کل بازار،** به جای `python fetch_data.py` این‌ها را بزن:
```powershell
python build_universe.py
python fetch_data.py --list universe.csv
```
بین این دو دستور، فایل `universe.csv` را باز کن و چند ردیفش را نگاه کن که نمادها درست باشند. دانلود اول کل بازار حدود ۲۰۰ تا ۳۰۰ مگ حجم دارد و ۲۰ تا ۴۰ دقیقه طول می‌کشد. اگر وسطش قطع شد، همان دستور را دوباره بزن تا از جایی که مانده ادامه دهد.

### مرحله‌ی ۲: فرستادن به گیت‌هاب (VPN روشن)

```powershell
git add .
git commit -m "update TSE data"
git push
```

اگر در نسخه‌ی اول پوشه‌ی `data/raw` را push کرده بودی، **یک بار** قبل از دستورهای بالا این را بزن:
```powershell
git rm -r --cached data/raw
```

### مرحله‌ی ۳: تحلیل در Colab

این لینک را باز کن و از منوی **Runtime → Run all** را بزن:

https://colab.research.google.com/github/houmanhaghi/Gold3nMind/blob/main/4-TSEPortfolio/analysis.ipynb

### کارهای دوره‌ای

**هر هفته:** VPN را خاموش کن و این‌ها را بزن:
```powershell
.venv\Scripts\Activate.ps1
python fetch_data.py --list universe.csv
python fetch_macro.py
```
بعد VPN را روشن کن، مرحله‌ی ۲ را تکرار کن و Colab را دوباره اجرا کن. این به‌روزرسانی فقط روزهای جدید را می‌گیرد، پس حجمش کم است (حدود ۱۰ مگ یا کمتر).

⚠️ دستور `fetch_data` را هر هفته **به همان شکلی بزن که بار اول زدی**. اگر یک هفته با `--list universe.csv` بزنی و هفته‌ی بعد بدونش، جدول‌ها فقط سبد خودت را نگه می‌دارند و بقیه‌ی بازار از تحلیل حذف می‌شود.

**هر ماه:**
- `python build_universe.py` را دوباره بزن تا نمادهای تازه‌وارد هم اضافه شوند.
- در سلول تنظیمات نوت‌بوک، عدد `INFLATION_ANNUAL` را با آخرین آمار تورم به‌روز کن.

### گزینه‌های بیشتر

```powershell
python fetch_data.py --only فملی اهرم      # فقط چند نماد
python fetch_data.py --years 3            # ۳ سال در جدول‌های ترکیبی (پیش‌فرض ۲)
python fetch_data.py --history 0          # نمادهای جدید: کل تاریخچه به جای حدود ۳ سال
python fetch_data.py --force              # همه‌چیز را از اول دانلود کن
python fetch_data.py --debug --only فملی   # جواب خام سرور (برای عیب‌یابی)
python build_universe.py --sectors        # صنعت هر نماد را هم بگیر (حدود ۱۵ دقیقه بیشتر)
```

## اگر tgju کار نکرد

فایل خودت را در `data/manual/` بگذار، با نام `DOLLAR.csv` یا `GOLD18.csv` یا `COIN.csv` یا `OUNCE.csv` و دو ستون:
```
date,close
1405/01/05,1035000
```
تاریخ شمسی یا میلادی هر دو قبول است. فایل دستی همیشه بر tgju اولویت دارد.

## نکته‌های روش

- **قیمت تعدیل‌شده:** بازده هر روز نسبت به «قیمت مبنا»ی بورس حساب می‌شود، پس افت قیمت بعد از افزایش سرمایه یا سود نقدی ضرر حساب نمی‌شود.
- **همبستگی روی بازده هفتگی**، نه قیمت؛ وگرنه تورم همه‌چیز را همبسته نشان می‌دهد.
- **ریسک روی ۱۲ ماه اخیر** حساب می‌شود، تا صندوق‌های جوان و قدیمی منصفانه مقایسه شوند.
- **امتیاز ترکیبی** بر پایه‌ی رتبه است، نه خود عددها؛ وزن‌ها در سلول تنظیمات نوت‌بوک قابل تغییرند.
- `data/raw/` به گیت‌هاب فرستاده نمی‌شود (برای کل بازار صدها مگابایت می‌شود). جدول‌های ترکیبی در `data/` فرستاده می‌شوند.

</div>
