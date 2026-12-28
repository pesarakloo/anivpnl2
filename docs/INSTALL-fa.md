# Ani VPN Control Panel — نسخه 1.0 آزمایشی اجرایی
پنل مدیریت VPN برای **سرور اختصاصی یا VPS مبتنی بر KVM با Ubuntu 24.04 LTS**.

## وضعیت پروژه
این مخزن شامل سورس واقعی API، پایگاه داده، نصب‌کننده، رابط مدیریتی و اتصال‌دهنده PPP/RADIUS است. در زمان تهیه بسته، محیط Ubuntu 24.04 با دسترسی روت، ماژول‌های شبکه، PostgreSQL و کلاینت VPN در دسترس نبود؛ بنابراین نصب کامل، احراز هویت RADIUS و تونل واقعی L2TP/IPsec هنوز در تست پذیرش تأیید نشده‌اند. نسخه را ابتدا روی یک ماشین آزمایشی تازه نصب کنید و پیش از فروش اشتراک، تمام موارد چک‌لیست انتهایی را انجام دهید. هیچ VPN واقعی در محیط ChatGPT راه‌اندازی نشده است.

## معماری
- Nginx (HTTPS) → FastAPI / Uvicorn روی 127.0.0.1:8890
- PostgreSQL محلی؛ اطلاعات حساب، طرح، نماینده، نشست، حجم، گزارش، تیکت، اعلان
- strongSwan (IKEv1/IPsec transport) → xl2tpd → pppd → FreeRADIUS (MS-CHAPv2)
- FreeRADIUS از viewهای خواندنی PostgreSQL احراز هویت می‌کند. pppd احراز هویت را به radius.so می‌سپارد.
- Agent با hookهای ip-up/ip-down، نشست را پس از احراز هویت قبول می‌کند؛ بررسی محدودیت اتصال، IP عمومی، شروع اعتبار اولین اتصال و shaping به کمک tc. هر حدود ۵ ثانیه از شمارنده‌های رابط PPP حسابداری می‌کند.
- ipset/iptables: UDP 1701 فقط درون IPsec اجازه عبور دارد. عبور ترافیک PPP فقط پس از پذیرش نشست و با lease کوتاه‌مدت مجاز است؛ اگر مانیتور متوقف شود، lease منقضی می‌شود.
- پنل UI مستقل HTML/CSS/JavaScript است (بدون Node.js)؛ رابط فارسی، واکنش‌گرا، شمسی/میلادی، حالت روشن/تیره. استقرار native systemd به دلیل وابستگی VPN به kernel، نه Docker.
- در نسخه فعلی حسابداری اصلی براساس آمار Linux PPP است، نه radacct SQL. FreeRADIUS پیام‌های accounting را در detail ثبت می‌کند. نمودار ساعت/روز UTC تجمیع می‌شود و برچسب زمان در مرورگر به تقویم انتخابی تبدیل می‌شود.

## نیازمندی‌ها
- VPS تازه Ubuntu 24.04 (64-bit) با IP عمومی IPv4، ترجیحاً KVM.
- پیشنهاد برای تست اولیه: 2 vCPU، 2GB RAM، فضای 20GB؛ ظرفیت‌سنجی حرفه‌ای نیازمند آزمون بار است.
- دسترسی sudo/root و اینترنت مخازن apt و PyPI؛ دسترسی kernel به PPP، IPsec/XFRM، iptables/ipset و tc.
- پیش از شروع Snapshot بگیرید. نصب‌کننده روی سرور دارای نصب قبلی nginx/PostgreSQL/FreeRADIUS/strongSwan/xl2tpd یا پوشه Ani VPN متوقف می‌شود. از نصب این اسکریپت روی سرور در حال سرویس‌دهی خودداری کنید.
- شبکه VPN پیش‌فرض 10.77.0.0/24، آدرس سرور داخلی 10.77.0.1، محدوده کلاینت 10.77.0.10–250. نباید با شبکه فعلی سرور یا کلاینت تداخل داشته باشد.

## نصب خودکار با یک دستور

روی یک VPS **تازه Ubuntu 24.04 LTS** با دسترسی sudo/root، دستور زیر را اجرا کنید. نصب‌کننده با پیام‌های انگلیسی IP عمومی یا دامنه را می‌پرسد و پس از تأیید شما سورس پروژه را دریافت و تمام پیش‌نیازها و سرویس‌ها را نصب می‌کند.

```bash
curl -fsSL https://raw.githubusercontent.com/pesarakloo/anivpnl2/main/setup-en.sh | sudo bash
```

اگر curl نصب نیست ابتدا با `sudo apt-get update && sudo apt-get install -y curl ca-certificates` آن را نصب کنید.

**نصب بدون پرسش (با تأیید صریح سرور تازه):**

```bash
curl -fsSL https://raw.githubusercontent.com/pesarakloo/anivpnl2/main/setup-en.sh | sudo bash -s -- --host YOUR_PUBLIC_IP --fresh-server
```

به جای `YOUR_PUBLIC_IP` آدرس عمومی IPv4 یا نام دامنه متصل به سرور را وارد کنید. پورت HTTPS پیش‌فرض 8443 است. برای مثال، می‌توانید `--port 8443` یا در صورت نیاز `--wan eth0` را به انتهای دستور اضافه کنید.

نصب‌کننده از شاخه main پروژه دریافت می‌شود. اجرای اسکریپت از اینترنت با دسترسی root فقط روی سرور اختصاصی و پس از بررسی سورس [setup-en.sh](../setup-en.sh) و [install.sh](../install.sh) و تهیه Snapshot توصیه می‌شود.

### نصب دستی (برای بررسی سورس قبل از اجرا)

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/pesarakloo/anivpnl2.git
cd anivpnl2
sudo bash install.sh --host YOUR_PUBLIC_IP --fresh-server
```

نسخه فعلی برای نصب تازه است، نه به‌روزرسانی خودکار یک سرور عملیاتی.

ورود اولیه:
```bash
sudo cat /etc/anivpn/initial-credentials
```

آدرس: `https://YOUR_PUBLIC_IP:8443`. نام کاربری مدیر: admin. رمز و PSK به‌شکل تصادفی ساخته شده‌اند و در فایل root-only بالا هستند. رمز مدیر را تغییر دهید، 2FA را فعال کنید و فایل credentials را پس از ثبت امن حذف کنید. PSK را از اطلاعات اتصال مشتری نیز می‌توان دریافت کرد.

برای استقرار با گواهی معتبر (قبل از شروع، فایل fullchain و کلید خصوصی باید موجود باشند):
```bash
sudo bash install.sh --host vpn.example.com --fresh-server --tls-cert /path/fullchain.pem --tls-key /path/privkey.pem
```
اگر گواهی داده نشود، installer یک گواهی Self-signed نودروزه می‌سازد. فقط برای آزمون کنترل‌شده استفاده کنید؛ fingerprint گواهی را از مسیر امن SSH مقایسه کنید و برای مشتریان از CA معتبر استفاده کنید. برای تعویض/تمدید، فایل‌های `/etc/anivpn/panel.crt` و `/etc/anivpn/panel.key` را با مجوز درست جایگزین کنید و `sudo nginx -t && sudo systemctl reload nginx` بزنید. TLS معتبر و firewall امنیتی پیش از انتشار لازم‌اند.

پورت‌های فایروال Cloud:
- TCP 8443 (HTTPS پنل؛ در صورت استفاده شخصی فقط IP مدیریت مجاز شود)
- UDP 500/4500 (IKE/NAT-T)، IP protocol 50 ESP برای کلاینتی که NAT-T ندارد.
- UDP 1701 به‌صورت خام نباید عمومی باشد؛ قوانین نصب آن را فقط درون IPsec می‌پذیرند. چک کنید قوانین ابری IPsec را مسدود نکنند.
- هیچ‌گاه 5432، 8890 و 1812/1813 را به اینترنت باز نکنید.
- SSH فعلی را بدون تغییر حفظ کنید. اگر firewall دیگری نصب می‌کنید، ترتیب chainها و عدم دسترسی خام L2TP را دوباره بررسی کنید.

## ساخت اولین کاربر
1. از داشبورد روی «ایجاد کاربر» بزنید. username با حروف انگلیسی کوچک، اعداد، نقطه، خط تیره و underscore (۳ تا ۴۸ نویسه)؛ رمز حداقل ۱۲ نویسه یا تولید خودکار.
2. پلن آماده یا تنظیمات سفارشی؛ مدت و حجم، تعداد اتصال، آپلود/دانلود و گزینه شروع از اولین اتصال را تنظیم کنید.
3. اطلاعات اتصال: سرور (همان IP/دامنه)، نوع L2TP/IPsec با PSK، PSK فایل initial-credentials، نام کاربری و رمز همان حساب.
4. مشتری با همان نام کاربری و رمز و نوع ورود «مشتری» به پنل خود وارد می‌شود. برای خرید آنلاین فعلاً درخواست تیکت ثبت می‌شود، پول واقعی پردازش نمی‌شود.
5. حجم‌ها برحسب GiB، قیمت‌ها تومان؛ سرعت Mbps. سرعت 0 یعنی نامحدود. فیلد سقف جداگانه کاربران برای دانلود/آپلود بر مبنای شمارنده تجمعی است؛ مقدار خالی سقف جداگانه را غیرفعال می‌کند. تمدید برای مدت و حجم کل انجام می‌شود؛ اگر سقف جداگانه تنظیم کرده‌اید برای تمدید آن را نیز ویرایش کنید.

## امکانات موجود در سورس
- مدیریت کاربران (ایجاد، ویرایش، بایگانی نرم، تعلیق/مسدود، رمز خودکار، اعتبار، حجم کل و جداگانه، سرعت، IP عمومی مقید، سقف اتصال، تمدید و ساخت گروهی، جست‌وجو، CSV سازگار Excel).
- داشبورد کاربران، گراف واقعی مصرف پس از اتصال، وضعیت منابع و سرویس‌ها، تاریخچه نشست‌ها و قطع درخواست‌شده، نمایش IP عمومی مشاهده‌شده توسط سرور و IP تونل.
- تعریف/ویرایش پلن حجمی و نامحدود، اعتبار روزانه تا چند ساله، قیمت و سقف اتصال.
- نماینده با اعتبار، تخفیف درصدی، سقف حساب، کاربران مختص همان نماینده، گزارش تراکنش‌ها؛ ساخت/تمدید با کسر اعتبار در transaction پایگاه داده.
- پنل مشتری، تیکت و پاسخ و بستن تیکت، درخواست خرید/تمدید، راهنمای اتصال، تغییر رمز.
- اعلان داخلی ثبت/تمدید، سه روز مانده به انقضا، ۹۰٪ حجم کل. نمایش وضعیت سرویس‌ها.
- احراز هویت دومرحله‌ای کاربران مدیریتی (TOTP با کلید دستی)، محدودیت ورود، cookie امن، CSRF، لاگ عملیات، نشست‌های ورود و ابطال، Nginx TLS.
- نسخه پشتیبان روزانه PostgreSQL، نگهداری ۱۴ روز، API واقعی JSON با session cookie و X-CSRF-Token برای تغییرات، تنظیم نام برند و موقعیت سرور.
- ثبت IPها برای مدیریت و حسابداری؛ مطابق قوانین حفاظت داده و اطلاع‌رسانی به کاربران، دوره نگهداری مناسب تعیین کنید. رمز VPN ذخیره plaintext ندارد؛ NT hash لازم MS-CHAPv2 داده حساس است و DB/backup باید حفاظت شوند.

## مواردی که فعلاً ارائه نشده‌اند
- VPN چند سرور از راه دور و انتقال کاربر، IKEv2، WireGuard، SSTP و OpenVPN (طراحی بعدی).
- ثبت نام خودکار و پرداخت آنلاین واقعی، تمدید خودکار، کد تخفیف عمومی، ارسال تلگرام/ایمیل، هشدار قطعی با کانال خارجی، مدیریت IP Pool/PSK/DNS از داخل UI (فعلاً تنظیم native)، IP تونل اختصاصی ثابت، تاریخ شروع آینده، آپلود لوگو، ترجمه کامل انگلیسی UI، XLSX بومی، کنترل دسترسی چند سطح مدیر و API token جدا. نقش admin/reseller/customer وجود دارد.
- پنل لیست تا ۱۰۰۰ کاربر و ۵۰۰ نشست اخیر نمایش می‌دهد؛ API کاربران از offset/limit پشتیبانی می‌کند. برای حجم فروش بالا، pagination کامل، rate-limit در سطح چند worker، آزمون بار، migration و مانیتورینگ خارجی لازم است.

## نکات امنیت و سازگاری
L2TP/IPsec با PSK مشترک، IKEv1 و MS-CHAPv2 یک گزینه قدیمی سازگاری است؛ PSK را محرمانه نگه دارید. برای امنیت و سازگاری بیشتر در آینده IKEv2 مبتنی بر گواهی یا WireGuard را در نظر بگیرید. به‌صورت پیش‌فرض DH Group14 (MODP2048) و AES فعال هستند. برخی نسخه‌های Windows به تنظیمات قدیمی نیاز دارند؛ گزینه اختیاری `--legacy-dh2` فقط برای آزمون سازگاری با DH2 قدیمی است و توصیه پیش‌فرض نیست. Android 12+ عموماً L2TP را در کلاینت داخلی ندارد؛ باید پشتیبانی کلاینت را بررسی کنید. چند کلاینت Windows پشت NAT یکسان ممکن است به علت محدودیت IPsec transport دچار مشکل شوند. عیب‌یابی در شبکه واقعی لازم است.
زمان قطع پس از انقضا یا تمام شدن حجم دوره‌ای است و ممکن است چند ثانیه مصرف مازاد ثبت شود؛ این سیستم حجم را به‌صورت بایت‌دقیق/خطای صفر تضمین نمی‌کند. سرعت با tc (download TBF و upload policing) اعمال می‌شود؛ jitter و افت بسته ممکن است رخ دهد.

## ادامه نصب پس از خطای EAP در FreeRADIUS

اگر نصب در مرحله بررسی پیکربندی FreeRADIUS با خطای `Failed to find 'Auth-Type EAP' section` متوقف شد، نصب را از ابتدا اجرا نکنید. برای ادامه از همان مرحله (بدون ایجاد مجدد دیتابیس، رمز مدیر و PSK)، دستور زیر را روی همان سرور با دسترسی root اجرا کنید:

```bash
curl -fsSL https://raw.githubusercontent.com/pesarakloo/anivpnl2/main/install.sh -o /root/anivpn-resume.sh && sudo bash /root/anivpn-resume.sh --resume
```

این حالت فقط زمانی اجرا می‌شود که فایل‌های مرحله قبلی، پیکربندی اختصاصی Ani VPN و پایگاه داده موجود باشند. ماژول پیش‌فرض EAP که در این پیکربندی استفاده نمی‌شود به خارج از mods-enabled منتقل و سپس FreeRADIUS بررسی می‌شود. در صورت خطای دیگری، آخرین خطوط خروجی را برای عیب‌یابی بررسی کنید. اگر نصب از قبل کامل شده یا سرویس‌های پنل فعال‌اند، حالت ادامه نصب متوقف می‌شود.

### رفع مشکل xl2tpd در مرحله آخر نصب

اگر همه سرویس‌ها فعال‌اند اما `xl2tpd` غیرفعال است، سرویس را مستقیماً شروع کنید:

```bash
sudo systemctl start xl2tpd.service
sudo systemctl is-active xl2tpd.service
curl -fsS http://127.0.0.1:8890/api/health
```

برای تأیید نهایی یک نصب تکمیل‌شده (بدون بازنویسی تنظیمات یا رمزها):

```bash
curl -fsSL https://raw.githubusercontent.com/pesarakloo/anivpnl2/main/install.sh -o /root/anivpn-finish.sh && sudo bash /root/anivpn-finish.sh --finish
```

`--finish` فقط سرویس‌ها و API را بررسی می‌کند؛ اگر سرویس خطایی داشته باشد نام و گزارش آن را نمایش می‌دهد. اتصال VPN از یک کلاینت واقعی باید جداگانه تست شود.

## بررسی وضعیت و خطا
```bash
sudo systemctl status anivpn-api anivpn-agent anivpn-firewall freeradius xl2tpd strongswan-starter postgresql nginx --no-pager
curl -fsS http://127.0.0.1:8890/api/health
sudo freeradius -XC
sudo ipsec statusall
sudo journalctl -u anivpn-agent -u xl2tpd -u freeradius -u strongswan-starter -n 100 --no-pager
sudo ipset list anivpn_active
sudo iptables -S ANIVPN_IN
sudo iptables -S ANIVPN_FWD
```
از قرار دادن خروجی‌هایی که ممکن است IP کاربران، PSK، hash یا کلید نشست‌ها داشته باشند در کانال عمومی خودداری کنید. FreeRADIUS debug فقط روی سرور آزمایشی و با داده آزمایشی.

## پشتیبان‌گیری و بازیابی
```bash
sudo systemctl start anivpn-backup.service
sudo ls -lh /var/backups/anivpn/
```
Backup فقط PostgreSQL را شامل می‌شود. فایل‌های /etc/anivpn، /etc/ipsec.*, /etc/xl2tpd، FreeRADIUS و /etc/ppp/options.anivpn را هم با رمزنگاری و دسترسی root در پشتیبان بیرونی جدا حفظ کنید. Restore نیازمند downtime و بررسی نسخه schema است. ابتدا یک کپی مستقل برای تست restore ایجاد کنید؛ هیچ دستور مخرب به‌صورت خودکار انجام نمی‌شود.

## چک‌لیست پذیرش پیش از فروش
- [ ] نصب روی Ubuntu 24.04 تازه بدون خطا، خدمات systemd فعال، HTTPS معتبر و فایروال صحیح.
- [ ] ساخت یک حساب تست بدون محدودیت، اتصال واقعی از یک کلاینت، مشاهده IP و مرور اینترنت.
- [ ] حساب با رمز غلط / مسدود / منقضی قبل از اتصال رد شود.
- [ ] اولین اتصال تاریخ شروع را فعال کند؛ اتصال دوم با سقف ۱ قطع شود.
- [ ] محدودیت IP عمومی با IP غلط مانع عبور ترافیک شود.
- [ ] انتقال داده واقعی، بررسی افزایش شمارنده آپلود و دانلود، عبور از سقف حجم و قطع شدن.
- [ ] آزمون سرعت با کلاینت و بررسی سقف‌های tc. قطع دستی و تغییر وضعیت کاربر، logout و 2FA.
- [ ] reboot، بازیابی firewall و agent، اطمینان از عدم عبور PPP در حالت قطع agent پس از پایان lease.
- [ ] تست کاربری نماینده A در برابر B و مشتریان؛ هر حساب فقط اطلاعات مجاز خود را ببیند.
- [ ] تست بازیابی Backup و تمدید TLS؛ سپس آزمون بار هم‌زمان در مقیاس مشتریان واقعی.

## ساختار فایل‌ها
- setup-en.sh: راه‌انداز تک‌دستوری انگلیسی از GitHub
- install.sh: نصب‌کننده native Ubuntu 24.04
- app/main.py: REST API
- app/schema.sql: مدل PostgreSQL و viewهای RADIUS
- app/security.py: احراز هویت و TOTP
- app/agent.py: پذیرش نشست، کنترل PPP، shaping، accounting و monitoring
- web/: HTML، CSS و JavaScript پنل
- deploy/: firewall، radius dictionary و backup
- tests/: آزمون‌های محلی و مولد پیش‌نمایش (به محیط تولید منتقل نمی‌شوند)

منابع فنی برای بررسی:
- https://manpages.ubuntu.com/manpages/noble/man8/pppd-radius.8.html
- https://manpages.ubuntu.com/manpages/noble/man8/pppd.8.html
- https://docs.strongswan.org/docs/latest/support/faq.html
- https://www.networkradius.org/doc/current/raddb/mods-available/sql.html
