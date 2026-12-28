# GHOST — موقع الخدمات الرقمية ولوحة الإدارة

هذا المشروع يعيد بناء الموقع بهوية GHOST (أسود وذهبي) بدل محتوى «أبو يزن للترميم» الظاهر حالياً على الرابط. يتضمن:

- واجهة عربية RTL متجاوبة مع الجوال والكمبيوتر.
- أقسام الرئيسية والخدمات ومن نحن والأعمال والتواصل.
- نموذج طلب يحفظ بيانات العملاء في قاعدة البيانات.
- لوحة إدارة خاصة على `/admin` لتعديل النصوص والخدمات والمشاريع وروابط التواصل ومراجعة الطلبات.
- بوت تيليجرام يستقبل إشعارات الطلبات ويتيح إدارة المحتوى وأرقام الطلبات بأوامر محمية بمعرّف المسؤول.
- دعم PostgreSQL للاستضافة، وSQLite للتجربة المحلية.

## بيانات العلامة الموجودة في التصميم

- الاسم: GHOST
- الوصف: DIGITAL DEVELOPMENT & TECHNOLOGY
- النشاط: حلول تقنية وخدمات رقمية
- الخدمات: المواقع الإلكترونية، التطبيقات، الأمن السيبراني، الأنظمة السحابية، خدمات التواصل الاجتماعي، والحلول الرقمية المخصصة.
- تيليجرام: `https://t.me/ki7011`
- البريد: `ghostteam7011@gmail.com`

لم تتم إضافة حسابات Instagram أو YouTube أو X لأن الصورة لا تعرض أسماء المستخدمين أو روابطها. أضف الروابط الصحيحة من لوحة الإدارة عند توفرها.

## تشغيل محلي للتجربة

يتطلب Python 3.11 أو أحدث.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -r requirements.txt
$env:ADMIN_USERNAME="admin"
$env:ADMIN_PASSWORD="ضع-كلمة-مرور-قوية-هنا"
$env:SECRET_KEY="ضع-قيمة-عشوائية-طويلة-هنا"
py app.py
```

افتح `http://127.0.0.1:5000` للموقع و`http://127.0.0.1:5000/admin` للوحة الإدارة. في التشغيل المحلي تحفظ البيانات في ملف `ghost.db`.

## النشر على Reverhost كموقع مستقل (دون المساس بموقع الترميم)

الرابط الذي أرسلته كان مثالاً على شركة الاستضافة فقط. **لا تربط هذا المجلد بتطبيق أبو يزن، ولا تنشر فوقه، ولا تغيّر إعداداته.** أنشئ مشروعاً وتطبيقاً جديدين لحساب GHOST؛ سيبقى تطبيق الترميم منفصلاً كما هو.

1. ثبّت أداة Reverhost وسجّل الدخول من PowerShell على Windows:

```powershell
irm https://reverhost.com/install.ps1 | iex
rever login
```

2. من مجلد `GHOST_DIGITAL_SITE` أنشئ مشروعاً وتطبيقاً جديدين باسم مستقل. إذا كان الاسم محجوزاً اختر slug آخر مثل `ghost-digital-team`:

```powershell
rever projects create ghost-digital
rever apps create ghost-digital --project ghost-digital
rever link --project ghost-digital --app ghost-digital
```

إذا ظهر أن اسم المشروع أو التطبيق مستخدم، غيّره إلى اسم متاح ثم استخدم الاسم نفسه في أوامر الربط. لا تستخدم `rever link` مع مشروع أو تطبيق أبو يزن.

3. أنشئ قاعدة بيانات خاصة بمشروع GHOST:

```powershell
rever db create ghost-main
rever db info
```

انسخ Connection string محلياً فقط؛ لا ترسله في المحادثة.

4. أنشئ قيمة عشوائية لـ `SECRET_KEY` وكلمة مرور قوية للوحة الإدارة. ثم اضبط المتغيرات (استبدل القيم التجريبية بقيمك):

```powershell
py -c "import secrets; print(secrets.token_urlsafe(48))"
rever env set APP_ENV=production ADMIN_USERNAME=admin
rever env set SECRET_KEY=ضع_القيمة_العشوائية
rever env set ADMIN_PASSWORD=ضع_كلمة_مرور_قوية
rever env set DATABASE_URL="ضع_رابط_PostgreSQL_الخاص_بمشروع_GHOST"
```

5. ارفع Dockerfile وانشر التطبيق الجديد:

```powershell
rever build dockerfile set -f Dockerfile
rever deploy
```

سيعرض Reverhost عنواناً مستقلاً على النطاق `*.reverhost.com` للتطبيق الجديد. استخدم العنوان الذي يظهر لك فعلياً في بقية الإعدادات؛ لا تفترض أن `ghost-digital.reverhost.com` متاح قبل إنشاء التطبيق. افتح `/admin` لإدارة الموقع.

6. إذا أردت لاحقاً نطاقاً خاصاً مثل `ghostteam.com`، اشترِ النطاق ثم أضفه من Reverhost واضبط سجل DNS حسب القيم التي يعرضها الأمر `rever domains list`.

**تنبيه:** خطة Reverhost المجانية قد تجعل التطبيق ينام بعد ساعة من عدم النشاط، ثم يستيقظ عند أول زيارة. راجع حدود الخطة قبل الاعتماد التجاري.

## ربط بوت تيليجرام

1. افتح `@BotFather` في تيليجرام، أنشئ بوتاً جديداً، وانسخ Bot Token.
2. عيّن بيانات البوت في الاستضافة:

```powershell
rever env set TELEGRAM_BOT_TOKEN=ضع_BOT_TOKEN
rever env set TELEGRAM_WEBHOOK_SECRET=ضع_القيمة_العشوائية_الثانية
```

3. أعد النشر لتطبيق المتغيرات:

```powershell
rever redeploy
```

4. على جهازك، من مجلد المشروع نفسه، سجّل Webhook. ضع القيم نفسها محلياً في PowerShell:

```powershell
$env:TELEGRAM_BOT_TOKEN="ضع_BOT_TOKEN"
$env:SITE_URL="https://عنوان-GHOST-الجديد.reverhost.com"
$env:TELEGRAM_WEBHOOK_SECRET="ضع_القيمة_العشوائية_الثانية"
py .\set_webhook.py
```

5. افتح البوت الذي أنشأته وأرسل `/id`. سيرد برقم Telegram ID الخاص بك. أضف الرقم إلى متغير الاستضافة:

```powershell
rever env set TELEGRAM_ADMIN_IDS=ضع_رقم_Telegram_ID
rever redeploy
```

بعدها أرسل `/start` للبوت. أمر `/id` متاح للتعرّف على رقمك، أما أوامر الإدارة فلا تعمل إلا للحسابات الموجودة في `TELEGRAM_ADMIN_IDS`.

## أوامر البوت

| الأمر | الوظيفة |
|---|---|
| `/start` أو `/help` | عرض التعليمات |
| `/id` | عرض رقم حساب تيليجرام |
| `/requests` | عرض آخر الطلبات الجديدة |
| `/done 3` | إغلاق الطلب رقم 3 |
| `/stats` | إحصائيات الطلبات |
| `/title عنوان جديد` | تعديل العنوان الرئيسي |
| `/description وصف جديد` | تعديل وصف الواجهة |
| `/notice نص التنبيه` | نشر تنبيه أعلى الموقع |
| `/notice_off` | إخفاء التنبيه |
| `/addservice العنوان | الوصف` | إضافة خدمة |
| `/delservice 2` | حذف الخدمة الثانية |
| `/addproject الاسم | التصنيف | الوصف` | إضافة مشروع |
| `/delproject 1` | حذف المشروع الأول |
| `/site` | عرض رابط الموقع وبيانات التواصل |

## ملاحظات أمان وتشغيل

- لا ترسل Bot Token أو كلمة مرور لوحة الإدارة أو مفاتيح قاعدة البيانات لأي شخص.
- لا تضع الأسرار في ملفات HTML أو CSS أو JavaScript. عيّنها كـ Environment Variables في Reverhost.
- لا تضع أي بيانات حساسة في قسم المشاريع العام؛ فهو ظاهر لجميع زوار الموقع.
- وظيفة الأمن السيبراني موصوفة كاختبار أمان مصرح به من مالك النظام.
- قاعدة PostgreSQL مطلوبة في الاستضافة لحفظ الطلبات والمحتوى بصورة دائمة. SQLite مخصص للتجربة المحلية.
- في خطة Reverhost المجانية قد يدخل التطبيق في وضع السكون بعد ساعة من عدم النشاط، وقد يتأخر أول طلب عند إيقاظه. راجع حدود خطتك الحالية قبل الاعتماد التجاري.
