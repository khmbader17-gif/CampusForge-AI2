# CampusForge AI

منصة لتحويل أفكار مشاريع الطلاب إلى تكوينات تقنية قابلة للتنفيذ. تكشف الفجوات الوظيفية، وتعيد التكوين تلقائيًا عند تعطل أي مورد، وتبحث عن أعمال مشابهة حول العالم. تعمل لكل أنواع المشاريع: الأجهزة وإنترنت الأشياء، والبرمجيات وتطبيقات الويب والجوال، والذكاء الاصطناعي والبيانات، والروبوتات، والصحة، والزراعة، والمنازل الذكية، والأمن، والتقنيات المساعدة، والتصميم الميكانيكي.
A platform that turns student project ideas into feasible technical configurations. It detects functional gaps, reconfigures when a resource fails, and finds related work worldwide. It works for every kind of project: devices and IoT, software, web and mobile apps, AI and data, robotics, health, agriculture, smart homes, security, assistive technology and mechanical design.

---

## بالعربية

### محتويات الحزمة
- `frontend/` واجهة الويب ثنائية اللغة (العربية والإنجليزية).
- `backend/` الخادم (Python وFastAPI) ومحرك FGAR بلغة Python والاختبارات.
- `docker-compose.yml` لتشغيل كل شيء: قاعدة بيانات PostgreSQL، والخادم، وCaddy الذي يصدر شهادة HTTPS تلقائيًا.
- `docs/` توثيق الواجهة البرمجية وقاعدة البيانات والمحرك.

### ما تحتاجه
1. خادم Linux بمعالجين وذاكرة 2 إلى 4 غيغابايت. يكفي خادم سحابي صغير أو خادم من قسم تقنية المعلومات في جامعتك.
2. تثبيت Docker مع Docker Compose على الخادم.
3. اسم نطاق (domain) يشير إلى عنوان IP الخادم، مع فتح المنفذين 80 و443.
4. اختياري: مفتاح واجهة الذكاء الاصطناعي (API) من console.anthropic.com لتفعيل استخراج الوظائف والاكتشاف الدولي والبحث عن المكونات. والبحث في الويب مفعّل لمؤسستك ما لم يوقفه مسؤول حسابك من الإعدادات هناك. هذه الخدمة مدفوعة حسب الاستخدام.

### الطريقة الأسهل: ملف الإعداد التلقائي
بعد نسخ المجلد إلى الخادم وفك ضغطه:
```
cd campusforge-platform
bash setup.sh
```
يسألك الملف بالعربية أو الإنجليزية عن النطاق وحساب المسؤول ونطاق بريد الجامعة، ثم يطلب مفتاح الذكاء الاصطناعي. يُكتب المفتاح مخفيًا على خادمك فقط، ويتحقق الملف منه مع Anthropic ويختار النماذج المتاحة لحسابك. بعدها ينشئ كلمات المرور السرية، ويثبّت Docker إن لم يكن مثبتًا، ويشغّل المنصة.

لتغيير مفتاح الذكاء الاصطناعي لاحقًا:
```
bash setup.sh --key
```

### التشغيل على Render (مجانًا، ودون شراء نطاق)
يحتوي المجلد على ملف `render.yaml` الذي ينشئ في Render خدمة الموقع وقاعدة بيانات PostgreSQL معًا، مع رابط HTTPS جاهز.
1. ارفع هذا المجلد إلى مستودع في GitHub (لا يحتوي الكود أي مفاتيح أو كلمات مرور، فكلها تُكتب في Render).
2. أنشئ حسابًا في render.com بالدخول عبر GitHub، واسمح له بالوصول إلى المستودع.
3. من لوحة Render اختر New ثم Blueprint، واختر المستودع.
4. املأ القيم التي يطلبها: `ADMIN_EMAIL` (بريد دخولك)، و`ADMIN_PASSWORD` (8 أحرف على الأقل)، و`ADMIN_NAME` (اسمك)، واختياريًا `INSTITUTION_NAME` و`ANTHROPIC_API_KEY`، ثم اضغط Deploy Blueprint.
5. بعد اكتمال البناء (5 إلى 10 دقائق تقريبًا) افتح الرابط الذي يظهر للخدمة `campusforge-ai`، وادخل بحساب المسؤول. رابط الطلاب هو الرابط نفسه مع `/students`.
6. لإضافة مفتاح الذكاء الاصطناعي لاحقًا أو تغييره: افتح خدمة `campusforge-ai` في Render، ثم Environment، ثم Add environment variable، واكتب الاسم `ANTHROPIC_API_KEY` والقيمة مفتاحك، ثم احفظ، فيعيد Render تشغيل الخدمة خلال دقيقة تقريبًا. بعدها من المنصة: «الإدارة» ثم «اتصال الذكاء الاصطناعي» ثم «اختبر الاتصال». لا تضع المفتاح أبدًا في GitHub أو في ملف أو محادثة.

حدود الخطة المجانية: تتوقف الخدمة بعد 15 دقيقة دون زيارات، ويستغرق أول فتح بعدها نحو دقيقة. وقاعدة البيانات المجانية (1 غيغابايت) تنتهي بعد 30 يومًا من إنشائها، مع مهلة 14 يومًا لترقيتها إلى خطة مدفوعة قبل حذف بياناتها.

التحديث التلقائي: كل تحديث يُرفع إلى فرع `main` في GitHub ينشره Render بنفسه (`autoDeployTrigger: commit` في `render.yaml`). تأكد مرة واحدة أن «Auto-Deploy» في إعدادات خدمة `campusforge-ai` على «On Commit». والصفحات المفتوحة تلاحظ النسخة الجديدة خلال 5 دقائق فتعرض زر «حدّث الصفحة».

إبقاء الموقع مستيقظًا: يفتح سير العمل `.github/workflows/keep-awake.yml` في GitHub الرابط `/healthz` كل 5 دقائق من 7 صباحًا إلى 10 مساءً بتوقيت مسقط، فلا يتوقف الخادم المجاني نهارًا (نحو 470 ساعة في الشهر من 750 ساعة مجانية). إن كان عنوان خدمتك مختلفًا فضعه في متغير المستودع `SITE_URL` (Settings ثم Secrets and variables ثم Actions ثم Variables). ولمعرفة حالة الموقع في أي وقت: Actions ثم Keep the site awake ثم Run workflow، فيعرض النسخة العاملة وحالة الذكاء الاصطناعي وقاعدة البيانات.

إذا تعذّر الوصول إلى قاعدة البيانات عند التشغيل (كأن تنتهي القاعدة المجانية)، يبقى الموقع يعمل على نسخة مؤقتة تُفقد بياناتها عند إعادة التشغيل، ويظهر للمسؤول تنبيه بذلك في لوحة التحكم.

### التشغيل اليدوي (بديل)
1. انسخ هذا المجلد إلى الخادم.
2. أنشئ ملف الإعدادات: `cp .env.example .env`
3. عدّل `.env`:
   - `DOMAIN` نطاقك.
   - `POSTGRES_PASSWORD` كلمة مرور قاعدة البيانات (حروف وأرقام فقط).
   - `SECRET_KEY` مفتاح عشوائي، يمكن توليده بالأمر `openssl rand -hex 32`
   - `ADMIN_EMAIL` و`ADMIN_PASSWORD` حساب المسؤول الأول.
   - `INSTITUTION_NAME` اسم جامعتك كما يظهر في صفحة الدخول.
   - `ALLOWED_EMAIL_DOMAINS` نطاق بريد جامعتك حتى لا يسجّل إلا طلابها.
   - `ANTHROPIC_API_KEY` إن أردت ميزات الذكاء الاصطناعي.
4. شغّل المنصة: `docker compose up -d --build`
5. افتح `https://نطاقك` وادخل بحساب المسؤول.

### بعد التشغيل
- من «الإدارة» ثم «كتالوج الموارد»: استورد مخزون مختبرك من ملف CSV، ووثّق الأسعار الفعلية.
- **اختيار الجامعة أو الكلية**: في «مشروع جديد» وفي إنشاء حساب الطالب يختار المستخدم جامعته أو كليته من قائمة بمؤسسات التعليم العالي في سلطنة عُمان (42 خيارًا في أربع مجموعات: الجامعات الحكومية مع فروع جامعة التقنية والعلوم التطبيقية الأحد عشر، والكليات والأكاديميات الحكومية، والجامعات الخاصة، والكليات الخاصة)، ويكتب أي اسم آخر تحت «أخرى». ويملأ الاختيار الدولة بعُمان، ويظهر الاسم بلغة الصفحة.
- **صفحة الطلاب**: يدخل الطلاب من `https://نطاقك/students`، ولا يرون (ما لم تفتح المنصة كاملة للحسابات الجديدة كما في المعرض أدناه) إلا صفحة واحدة يكتبون فيها عنوان فكرتهم ووصفها ويرسلونها إليك، ثم يتابعون حالتها وردّك. ويرفض الخادم أي طلب آخر من حساباتهم (المشاريع والمحرك والذكاء الاصطناعي والإدارة).
- تصل الأفكار إلى صفحة «أفكار الطلاب» مع عدّاد للأفكار الجديدة. اختر لكل فكرة قرارًا (قيد المراجعة، أو مقبولة، أو تحتاج تعديلًا، أو غير مقبولة) واكتب ردًّا يراه الطالب، أو اضغط «ابدأ مشروعًا من هذه الفكرة» لتنتقل إلى «مشروع جديد» وفيه وصفها.
- **مباشرة ومن أي جهاز**: تظهر الفكرة الجديدة في «أفكار الطلاب» عند المسؤول والمشرفين خلال ثوانٍ دون تحديث الصفحة، مع تنبيه باسم المرسل وعلامة «وصلت للتو»، ولا تتغير الصفحة وأنت تكتب ردًّا. وفي جهاز الطالب يظهر القرار والرد تلقائيًا كذلك.
- من الصفحة نفسها تدير صفحة الطلاب: تفتح استقبال الأفكار أو تغلقه، وتكتب رسالة تظهر لهم، وتحدد من ينشئ الحسابات (الطالب بنفسه، أو الطالب بعد موافقتك، أو أنت فقط)، وتعاين الصفحة كما يراها الطلاب. وإلى أن تحفظ هذه الإعدادات أول مرة يُعمل بقيمتي `ALLOW_SIGNUP` و`AUTO_APPROVE_SIGNUPS`.
- من «الإدارة» ثم «الحسابات» تنشئ حسابات الطلاب، وتعيّن كلمة مرور جديدة لمن نسيها. وإذا أردت أن يستخدم طالب المنصة كاملة فغيّر دوره إلى «طالب: المنصة كاملة».
- **المشرفون**: من صفحة «المشرفون» تضيف مشرفين يساعدونك في إدارة المنصة والبحث، وتختار لكل مشرف الخدمات التي يستخدمها من 11 صلاحية (الجدول أدناه)، أو باختيار سريع: «مساعد بحث»، «مراجع أفكار»، «مسؤول شؤون الطلاب»، «كل الصلاحيات». يدخل المشرف من رابط المنصة نفسه بالبريد وكلمة المرور اللذين تعطيهما له، فلا يرى في القائمة إلا ما سمحت به، ويرفض الخادم كل ما عداه برمز `no_permission`. ويسري أي تغيير من الطلب التالي للمشرف دون أن يعيد الدخول، ويمكنك إيقاف حسابه أو تعيين كلمة مرور جديدة له في أي وقت. وتبقى لك وحدك إضافة المشرفين وتغيير صلاحياتهم وحسابات المسؤولين.
- **اتصال الذكاء الاصطناعي** (للمسؤول، من «الإدارة»): يبيّن هل المفتاح مضبوط على الخادم (ولا يعرض منه إلا آخر أربعة أحرف)، ويختبر الاتصال بطلب قصير جدًا، ومع البحث في الويب ببحث واحد، ويشرح سبب أي إخفاق (مفتاح مرفوض، أو لا رصيد، أو نموذج غير متاح، أو البحث في الويب متوقف) وما تفعله. ويعرض الاستخدام في آخر 24 ساعة و30 يومًا والإخفاقات حسب السبب، وتضبط منه الحد اليومي لطلبات كل حساب وللمنصة كلها، فيسري فورًا دون إعادة نشر، ولا تُحتسب الطلبات التي رفضتها الخدمة. وإذا كان البحث في الويب متوقفًا لمؤسستك تصل الإجابات دونه وتُعلَّم بأنها «لم يُتحقق منها»، ويعيد الخادم المحاولة بعد ساعة.
- يبقى مشروع كل طالب خاصًا به حتى يضغط «إرسال إلى المشرف». عندها يظهر عندك في «مشاريع الطلاب» مع فحص يجريه الخادم بمحرك FGAR.
- **الاكتشاف الدولي لأي فكرة**: يصف المستخدم أي فكرة دون اسم أو مشروع أو تصنيف، ويختار إن شاء أين يبحث (العالم كله، أو دول الخليج، أو الشرق الأوسط وشمال أفريقيا، أو أوروبا، أو غيرها)، ثم يضغط زر البحث، فتظهر الأعمال المشابهة حول العالم مع التحقق من مصادرها، دون أن يظهر اسم أي مشروع أو تُحفظ النتائج في مشروع. وزر «حوّل فكرتي إلى مشروع» يفتح «مشروع جديد» وفيه الوصف.
- **بحث حقيقي فقط**: لا يعمل الاكتشاف الدولي إلا بالبحث المباشر في الإنترنت، ولا يُعرض فيه إلا ما أعاد البحث صفحته (ويظهر الباقي عند «اعرض الكل» موسومًا بأنه «غير موثّق»). وإذا كان البحث في الويب متوقفًا لا يُجرى أي بحث من ذاكرة النموذج، بل تقول الصفحة كيف يُفعَّل.
- **فكرة جديدة مميزة**: بعد كل بحث مكتمل يبتكر الذكاء الاصطناعي تلقائيًا فكرة جديدة تحافظ على هدف الفكرة الأصلية وتختلف عن كل الأعمال التي وُجدت، ويبحث عنها في الإنترنت قبل اقتراحها حتى لا تكون موجودة. وتعرض المنصة الثغرة التي تسدّها وكيف تعمل وما يميّزها وفيمَ تختلف عن أقرب الأعمال وخطوات البداية والصفحات التي أعادها البحث، مع أزرار «فكرة أخرى» و«حوّلها إلى مشروع» و«انسخ». ويُحتسب كل بحث مع فكرته طلبين من حد طلبات الذكاء الاصطناعي اليومي.
- أما بحث المشروع المفتوح نفسه فهو في «الأعمال المشابهة لهذا المشروع» (من التقرير أو تحضير المناقشة): بعده، إذا كانت فكرة المشروع موجودة يقترح «مكتشف الميزات الجديدة» ميزات لم يستخدمها أيٌّ من الأعمال التي وُجدت، ويتحقق محرك FGAR من كل ميزة على المشروع نفسه (التكلفة الإضافية والأيام والقطع الجديدة وهل يبقى ضمن الميزانية)، ثم تُضاف بضغطة.
- وإذا وجد الاكتشاف الدولي الفكرة موجودة، يبدأ الذكاء الاصطناعي تلقائيًا البحث في الويب عن ميزات لا تقدمها المشاريع والمنتجات المشابهة، ويعرض لكل ميزة ما تحقق منه والصفحات التي راجعها، ثم يفحصها محرك FGAR قبل إضافتها بضغطة. ويأتي زر «ابحث عن ميزات أخرى» بميزات جديدة دون تكرار. (يعمل البحث في الويب عند تفعيل `CLAUDE_WEB_SEARCH`.)
- **التحقق من المصادر**: في الاكتشاف الدولي وكل إجابة تستخدم البحث في الإنترنت، يُرسل الخادم مع الإجابة قائمة الصفحات التي أعادها البحث فعلًا، ولا يعرض الموقع رابطًا إلا إذا طابق إحداها، ويُعلَّم ما لا يطابقها بأنه «غير موثّق» ويُخفى رابطه. وإذا كان البحث في الإنترنت معطّلًا تُعلَّم النتائج بأنها «لم يُتحقق منها».
- **صمود المشروع**: قبل شراء القطع، يعطّل محرك FGAR كل قطعة في المشروع واحدة بعد الأخرى ويبحث لكل تعطّل عن أفضل إصلاح ضمن الميزانية والموعد، ثم يعطي «مؤشر الصمود» من 100 مع نقاط الضعف (ما يتوقف وأفضل إصلاح) والقطع الاحتياطية التي ترفع المؤشر أكثر، وتُحسب تكلفتها من الميزانية. يجري الاختبار في المتصفح بمحرك الواجهة نفسه، ويُحفظ ملخصه والقطع الاحتياطية مع المشروع، فيظهر في لوحة المشروع والتقرير وسجل النشاط.
- **هامش الأمان**: تبويب «الميزانية والموعد» في صفحة الصمود يبيّن إلى أي حد يمكن أن تُخفَّض الميزانية أو ترتفع الأسعار أو يُقدَّم الموعد أو يتأخر الشحن قبل أن يفشل المشروع، بالتصميم الحالي وبأفضل تصميم يمكن الانتقال إليه، ويقترح تصميمًا أرخص أو أسرع إن وُجد دون خسارة، ومعه أداة «ماذا لو؟» ورسم لكل التصاميم.
- **احتياط المختبر المشترك**: صفحة يختبر فيها المحرك صمود كل المشاريع، ثم يختار القطع الاحتياطية التي تحمي أكبر عدد منها بميزانية المختبر (حل دقيق)، ويعرض أثرها على كل مشروع وقائمة الشراء (CSV) ونقاط الضعف التي لا تغطيها قطعة احتياطية.
- **تحضير المناقشة**: أسئلة متوقعة من لجنة المناقشة لكل مشروع، بإجابات نموذجية مبنية على تحليل المحرك (اختيار القطع، والأعطال، والهوامش، والتكلفة والمدة، وأقرب عمل مشابه)، مع وضع للتدرّب يُحفظ تقدمه مع المشروع، وطباعة.
- الكتالوج المرجعي (الإصدار 3) يضم 150 قطعة وخدمة في 14 فئة، من الحساسات والمحركات والبطاريات والطباعة ثلاثية الأبعاد إلى الاستضافة وقواعد البيانات وخدمات تسجيل الدخول وأطر التطبيقات والنماذج اللغوية، مع 17 مشروعًا نموذجيًا من 15 مجالًا. وتُرقّى الكتالوجات المحفوظة من الإصدار الأول تلقائيًا عند تشغيل الخادم دون أن تضيع أي تعديلات عليها.
- **أفكار فورية لأي شيء** في «استوديو الاستدامة»: يكتب الطالب أو المحكّم أي شيء قديم بالعربية أو الإنجليزية فتظهر فورًا أفكار من مكتبة مدمجة (102 شيء و128 فكرة) دون ذكاء اصطناعي: فكرة سريعة، واستخدام عملي، ومشروع تقني يصبح مشروعًا بضغطة. وإذا لم تعرف المكتبة الشيء تسأل عن مادته، وتُعلَّم النفايات الخطرة ولا تُقترح لها إلا أفكار التخلص الآمن.
- في «استوديو الاستدامة» يحوّل «مطابِق الإنقاذ» جهازًا قديمًا إلى قطع يفهمها المحرك، ثم يشغّل FGAR على كل مشروع ليعرض ما تجعله أرخص أو أسرع، مع فحص سلامة قبل أي تفكيك. المشاريع التي تُنشأ منه تحمل قطعها المستعادة، ويتحقق الخادم منها قبل اعتمادها.

### في المعرض: تجربة المحكمين
1. من «أفكار الطلاب» اختر في «حسابات الطلاب»: «ينشئ الطالب حسابه ويدخل مباشرة»، واكتب رسالة للمحكمين تظهر أعلى صفحتهم، ثم احفظ.
2. يفتح المحكم من جواله `https://<رابط الخدمة>/students`، أو يضغط «أرسل فكرتك إلى المشرف» في الموقع العام (رمز QR في البوستر)، فينشئ حسابًا بالاسم والبريد وكلمة مرور ويرسل فكرته.
3. اترك «أفكار الطلاب» مفتوحة على جهاز الجناح: تصل إليها الأفكار مباشرة، وتبقي الخادم المجاني يعمل طوال المعرض (يتوقف بعد 15 دقيقة دون زيارات). افتحها قبل بدء التحكيم بدقيقتين، لأن أول فتح بعد التوقف يستغرق نحو دقيقة.
4. أضف المشرف من صفحة «المشرفون» بالاختيار السريع «مراجع أفكار»، فيرى الأفكار نفسها من جهازه ويرد عليها.
5. يظهر المحكمون المتصلون بشبكة المعرض نفسها للخادم بعنوان واحد، لذلك يسمح الخادم بستين حسابًا جديدًا لكل عنوان كل 15 دقيقة.
6. ليجرّب المحكمون المنصة كاملة مع الذكاء الاصطناعي: في «أفكار الطلاب» اختر «تستطيع الحسابات الجديدة: استخدام المنصة كاملة مع الذكاء الاصطناعي» واحفظ، ثم اضبط في «الإدارة» ثم «اتصال الذكاء الاصطناعي» حدًا يوميًا لكل حساب وحدًا للمنصة كلها، واضغط «اختبر الاتصال». يفتح المحكم الرابط الرئيسي للخدمة ليجرّب المنصة، أو `/students` ليرسل فكرة. وبعد المعرض أعد الاختيار إلى «إرسال الأفكار فقط»، وتحتفظ الحسابات التي أُنشئت بأدوارها.

### الأدوار
| الدور | ما يستطيعه |
|---|---|
| طالب: يرسل الأفكار فقط (دور كل حساب طالب جديد، ما لم تفتح المنصة كاملة للحسابات الجديدة) | صفحة الطلاب وحدها: كتابة فكرة وإرسالها، ومتابعة حالتها وردّ المشرف، وتغيير كلمة مروره |
| طالب: المنصة كاملة | مشاريعه الخاصة، والإرسال إلى المشرف، وإرسال الأفكار |
| مشرف | الصلاحيات التي تختارها له فقط (انظر الجدول التالي). المشرف الذي لم تُحفظ له صلاحيات بعد يأخذ الصلاحيات الافتراضية: المشاريع، والذكاء الاصطناعي، والكشف الدولي، واستوديو الاستدامة، والاطلاع على الأفكار ومراجعتها، ومشاريع الطلاب المرسلة |
| مسؤول | كل شيء، وإضافة المشرفين وتحديد صلاحياتهم |

### صلاحيات المشرفين
| المجموعة | الصلاحية | ما تسمح به |
|---|---|---|
| البحث والمشاريع | المشاريع ومحرك FGAR (`projects`) | إنشاء المشاريع وتحليلها وتخطيطها وكتابة تقاريرها |
| | الذكاء الاصطناعي في المشاريع (`ai`) | استخراج المشروع من وصفه واقتراح قطع حقيقية |
| | الكشف الدولي والميزات الجديدة (`discover`) | البحث في الويب عن الأعمال المشابهة وعن ميزات لا يستخدمها أحد |
| | استوديو الاستدامة (`sustain`) | تحويل الأشياء القديمة والنفايات إلى أفكار مشاريع |
| أفكار الطلاب ومشاريعهم | الاطلاع على أفكار الطلاب (`ideas_view`) | قراءة الأفكار ومعرفة أصحابها |
| | مراجعة الأفكار والرد عليها (`ideas_review`) | تحديد قرار كل فكرة وكتابة رد يقرؤه الطالب |
| | حذف الأفكار (`ideas_delete`) | حذف الأفكار نهائيًا |
| | مشاريع الطلاب المرسلة (`submissions`) | عرض المشاريع المرسلة وفتح نسخ منها للمراجعة |
| إدارة المنصة | إعدادات صفحة الطلاب (`student_page`) | فتح الصفحة للأفكار أو إغلاقها، ورسالة الطلاب، ومن ينشئ الحسابات، وما تستطيعه الحسابات الجديدة |
| | حسابات الطلاب (`students`) | إضافة حسابات الطلاب والموافقة عليها أو إيقافها وتعيين كلمات مرور جديدة (حسابات الطلاب فقط) |
| | كتالوج القطع المشترك (`catalog`) | تعديل الكتالوج والفئات المشتركة لكل المستخدمين وتوثيق الأسعار |

بعض الصلاحيات تحتاج غيرها فتُضاف معها تلقائيًا: البحث يحتاج المشاريع، والمراجعة والحذف يحتاجان الاطلاع على الأفكار.

### النسخ الاحتياطي والتحديث
- نسخة احتياطية: `docker compose exec db pg_dump -U campusforge campusforge > backup.sql`
- التحديث: استبدل الملفات ثم `docker compose up -d --build`

### تجربة محلية دون نطاق
```
pip install -r backend/requirements.txt
cd backend
COOKIE_SECURE=false python -m uvicorn app.main:app --port 8000
```
ثم افتح http://127.0.0.1:8000 وأنشئ أول حساب، وسيصبح هذا الحساب حساب المسؤول تلقائيًا إذا لم تحدد `ADMIN_EMAIL`.

### الاختبارات
```
pip install -r backend/requirements-dev.txt
cd backend && pytest && python scripts/benchmark.py
```
تتحقق الاختبارات من السيناريوهات العشرة المطلوبة، ومن تطابق محرك Python مع محرك المتصفح، ومن الحسابات والصلاحيات والإرسال، ومن مطابِق الإنقاذ (تطابق نسختي Python والمتصفح في 374 حالة، وفحص القطع المستعادة في الخادم)، ومن مستخرج الوظائف دون اتصال (تطابق النسختين في 95 نصًا بالعربية والإنجليزية)، ومن ترقية الكتالوجات المحفوظة، ومن صفحة الطلاب (منع حسابات الأفكار من كل ما عداها، والمراجعة، وإعدادات الصفحة، وإعادة تعيين كلمة المرور).

### ملاحظات مهمة
- الأمان: كلمات المرور مشفّرة بـ scrypt، والجلسات في ملفات تعريف آمنة، مع حماية من طلبات المواقع الأخرى وتحديد لمحاولات الدخول. استخدم HTTPS دائمًا، وهو يعمل تلقائيًا عبر Caddy.
- عند استخدام ميزات الذكاء الاصطناعي، يُرسَل وصف المشروع إلى مزوّد الخدمة (Anthropic) عبر الخادم.
- الكتالوج المرجعي يضم منتجات حقيقية بأسعار استرشادية حتى يتم توثيقها.
- الدخول حاليًا بالبريد وكلمة المرور مع تقييد نطاق الجامعة. يمكن لاحقًا إضافة الدخول الموحد عبر Microsoft أو Google.
- قبل نشر المنصة علنًا، استشر وكيل براءات إن كنت تنوي حماية الفكرة، لأن الإفصاح العلني قد يؤثر في شرط الجِدّة.

---

## English

### Requirements
A Linux server (2 vCPU, 2 to 4 GB RAM) with Docker and Docker Compose, a domain pointing to it, and ports 80 and 443 open. Optional: an AI API key from console.anthropic.com; web search is on for your organisation unless its administrator turned it off there.

### Easiest start
Copy the folder to the server, then run `bash setup.sh`. It asks for the domain, the administrator account, the allowed email domains and the AI API key (typed hidden, checked with Anthropic), writes `.env`, installs Docker if needed and starts everything. Change the AI key later with `bash setup.sh --key`.

### Render (free, no domain needed)
`render.yaml` creates the web service and a PostgreSQL database on Render, with an HTTPS address. Push this folder to a GitHub repository (it holds no keys or passwords: those are typed into Render), sign up at render.com with GitHub, choose New > Blueprint and the repository, fill in `ADMIN_EMAIL`, `ADMIN_PASSWORD` (at least 8 characters), `ADMIN_NAME` and optionally `INSTITUTION_NAME` and `ANTHROPIC_API_KEY`, then Deploy Blueprint. Open the address of the `campusforge-ai` service and sign in; students use the same address with `/students`. To add or change the AI key later, open the `campusforge-ai` service on Render, then Environment, add `ANTHROPIC_API_KEY` with your key and save: Render restarts the service in about a minute. Then, in the platform, choose Admin > AI connection > Test the connection. Never put the key in the repository, a file or a chat. On the free plan the service sleeps after 15 minutes without visits (the next visit takes about a minute), and the free database (1 GB) expires 30 days after creation, with 14 days to upgrade it before its data is deleted.

Automatic updates: every push to `main` deploys by itself (`autoDeployTrigger: commit` in `render.yaml`); check once that Auto-Deploy on the `campusforge-ai` service's Settings page is On Commit; pages already open notice the new version within 5 minutes and offer a Reload button. Staying awake: the GitHub workflow `.github/workflows/keep-awake.yml` opens `/healthz` every 5 minutes from 7:00 to 22:00 Muscat time, so the free service does not sleep in the daytime (about 470 of the 750 free hours a month); if your service has another address, put it in the repository variable `SITE_URL`. Run it by hand (Actions > Keep the site awake > Run workflow) to see the live version and the AI and database status. If the database cannot be reached at start-up (an expired free database, say), the site keeps running on a temporary copy whose data is lost on restart, and the administrator's dashboard says so.

### Manual start
1. Copy this folder to the server and run `cp .env.example .env`.
2. Edit `.env`: `DOMAIN`, `POSTGRES_PASSWORD` (letters and digits), `SECRET_KEY` (`openssl rand -hex 32`), `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `INSTITUTION_NAME`, `ALLOWED_EMAIL_DOMAINS`, and optionally `ANTHROPIC_API_KEY`.
3. Run `docker compose up -d --build` and open `https://<your-domain>`.

### Architecture
Caddy (HTTPS) forwards to the FastAPI app, which serves the bilingual web client and the API and stores data in PostgreSQL. The FGAR engine lives in `backend/app/fgar/engine.py`; the web client runs an identical engine for instant interaction, and `tests/test_equivalence.py` proves both agree. The Salvage Matcher (`backend/app/fgar/salvage.py`) runs the engine in reverse: it maps an unwanted device onto the engine's vocabulary behind a safety gate and reports which projects its parts make cheaper, faster or possible; `tests/test_salvage.py` checks it against the browser version. After global discovery, when the idea already exists, the novelty finder proposes features that none of the found works uses; the FGAR engine checks each one on the student's own project (added cost, days and parts, and whether it stays within budget) and adds it in one step. When the idea already exists, the AI also starts by itself to search the web for features that similar projects and products do not offer, shows what it checked and the pages it read for each one, and the engine checks each before it can be added; "Look for other features" asks again without repeats. The resilience test makes each part of a project fail in turn, looks for the best fix within budget and deadline (adaptive, then global reconfiguration), and gives a resilience index out of 100 with the weak points and the spare parts that raise it most; spares are paid from the budget. It runs in the web client on the same engine, and its summary and the chosen spares are saved with the project. Source verification: when an answer used web search, `/api/ai/json` ends with the pages the search returned (see `docs/API.md`), and the client shows a link only when it matches one of them; works it cannot match are marked Not verified. Safety margins (Budget and deadline tab) collect the designs that up to four global searches find, and show how far the budget, the deadline, prices and deliveries can move before the project fails, for the current design and the best one, with a "what if" tool and a chart of the designs. Shared lab spares run the resilience test on every project and choose, by an exact knapsack, the spare units that protect the most projects for the lab's budget. Defense preparation builds the questions a committee is likely to ask, each answered from the engine's own analysis, with practice marks saved per project. All three run in the web client and are described in `docs/FGAR-ENGINE.md`. The reference catalog (version 3) holds 150 parts and services in 14 categories, from sensors, motor drivers, batteries and 3D printing to hosting, databases, sign-in services, app frameworks and language models, with 17 example projects from 15 fields; the offline parser covers all of them in English and Arabic (`tests/test_parser.py`). Saved catalogs from earlier versions are upgraded at start-up without losing edits. See `docs/` for the API, the schema and the engine.

### Students' page
Students sign in at `https://<your-domain>/students`. Unless you open the whole platform to new accounts (see the fair below), a new student account can only write a project idea (a title and a description) and send it to you, then follow its status and your reply; the server refuses every other request from such an account. Ideas arrive on the "Students' ideas" page with a counter of new ones. They appear there within seconds without reloading, announced with the sender's name and marked "Just arrived", and the page is not redrawn while you are typing a reply; the student's page shows your decision and reply the same way. For each idea you choose a decision (under review, accepted, needs changes, not accepted), write a reply the student reads, or start a project from it. The same page controls the students' page: accepting ideas or not, a message shown to students, who creates accounts (students themselves, students after your approval, or only you) and a preview of the page as students see it. Until you first save these settings, `ALLOW_SIGNUP` and `AUTO_APPROVE_SIGNUPS` apply. In Accounts you create student accounts, set a new password for a student who forgot theirs, and open the whole platform to an account by changing its role to "Student: whole platform".

### At a fair: judges try it on their own phones
On "Students' ideas", set Student accounts to "Students create their account and sign in at once", write a message for the judges and save. Judges open `https://<your service>/students` (or "Send your idea to the supervisor" on the public site), create an account with a name, an email and a password, and send an idea. Keep "Students' ideas" open on the booth's computer: ideas arrive there live, and its refreshes keep a free Render service awake all day (open it a couple of minutes before judging starts, since the first visit after a sleep takes about a minute). To let judges try the whole platform, AI included, set New accounts can to "Use the whole platform, AI included" on the same page, set daily limits under Admin > AI connection and test the connection; judges then open the service's main address to try the platform, and `/students` to send an idea. Switch it back to "Send ideas only" after the fair: accounts made in between keep their role. Add your supervisor on the Supervisors page with the "Ideas reviewer" preset to review the same ideas from their own device. Judges on the venue's Wi-Fi reach the server from one address, so up to 60 sign-ups per address are accepted every 15 minutes.

### Sustainability Studio: instant ideas
Type any old item in Arabic or English and ideas appear at once from a built-in library (102 items, 128 ideas), with no AI: a quick idea, a practical use and a tech project that becomes a project in one click. An item the library does not know gets ideas for the material it is made of, and hazardous waste gets safe-disposal ideas only. With the AI key set, AI ideas are added after the library's.

### Global discovery
Describe any idea, with no name, project or category, optionally choose where to search (worldwide, the Gulf countries, the Middle East and North Africa, Europe, North America, Latin America, Asia and the Pacific or Sub-Saharan Africa), and press Search: similar work from around the world appears, each source checked against the pages the web search returned. No project name is shown and nothing is saved into a project; "Turn my idea into a project" opens New project with the description. An open project's own search, with its overlap with each work and the new features the engine checks on the project, is under "Similar work for this project", reached from the report and defense preparation.

### AI connection
Admin > AI connection (administrators only) shows whether the key is set on the server (only its last four characters are ever shown), tests the connection with one very short request and, if asked, with one web search, and explains any failure in plain words with what to do: a rejected key, no credit or a spend limit, a model the key cannot use, a rate limit, web search turned off for the organisation, or no connection. It shows usage over the last 24 hours and 30 days, with failures by reason, and sets the daily number of AI requests per account and for the whole platform: the choice is saved in the database and applies at once (until it is saved, `AI_DAILY_LIMIT` and `AI_DAILY_TOTAL` apply), and requests the AI service refused do not count. When the organisation behind the key has web search turned off, answers come without it, marked Not checked, and the server tries again after an hour or after a web-search test that works. While a web search runs, the answer carries a keep-alive marker every `AI_HEARTBEAT_SECONDS` (15), so proxies never close it as idle; the web client removes it.

### Supervisors and permissions
On the Supervisors page you add supervisors who help you run the platform and research, and choose for each one exactly which services they can use, from 11 permissions in three groups, or with a quick choice (research assistant, ideas reviewer, students manager, all permissions):
- Research and projects: `projects` (projects and the FGAR engine), `ai` (project extraction and real parts), `discover` (global discovery and new features, with web search), `sustain` (the Sustainability Studio).
- Students' ideas and projects: `ideas_view`, `ideas_review`, `ideas_delete`, `submissions`.
- Running the platform: `student_page` (the students' page settings, including what new accounts can do), `students` (student accounts only), `catalog` (the shared catalog and categories, for everyone).

Supervisors sign in at the platform's address and see only what they were given; the server refuses everything else with `403 no_permission`, and a change applies to the supervisor's next request. Research needs `projects`, and reviewing or deleting ideas needs `ideas_view`; these are added automatically. Adding supervisors, changing permissions and administrator accounts stay with administrators. A supervisor without a saved choice (for example one made before this version) has the default set: `projects`, `ai`, `discover`, `sustain`, `ideas_view`, `ideas_review`, `submissions`. The `permissions` column is added to an existing database at start-up.

### Notes
The web client is a single-page application without a framework, reused from the browser version; it could be migrated to Next.js later. Accounts use email and password with domain restrictions; single sign-on can be added. Reference catalog prices are indicative until verified. Project descriptions are sent to the AI provider (Anthropic) only when the AI features are used.
