# تحديث قائمة السوفتات من MediaFire

## مصدر البيانات

يقرأ `scripts/update_softs_manifest.py` قائمة المصادر من `softs/sources.json` ثم يستخدم MediaFire API العام `folder/get_content.php` لقراءة أسماء الملفات وأحجامها وروابطها. لا يحتاج API key أو كلمة مرور. كل مصدر يحدد مجموعة `category` داخل `softs/manifest.json`.

لإضافة مجلد جديد: أضف عنصرًا إلى مصفوفة `sources` في `softs/sources.json` مع `type: mediafire_folder` و`key` الخاص بالمجلد واسمه و`category`. استخدم معرّف مجموعة موجودًا، أو أضف مجموعة جديدة أولًا إلى manifest مع اسم عربي و`files: []`. بعد ذلك كل تشغيل يفحص المصدر تلقائيًا.

## تنفيذ دورة يومية

1. افتح الفرع `main` للريبو من جلسة GitHub المحفوظة.
2. شغّل `python3 scripts/update_softs_manifest.py --report softs/last-sync.json` باستخدام Python القياسي والإنترنت.
3. افحص تقرير `new_files` و`source_errors`، ثم راجع الفرق في `softs/manifest.json`.
4. إذا أضاف التقرير ملفات، اعتمد `softs/manifest.json` فقط من خلال واجهة GitHub. لا تغيّر أو تستبدل إدخالات موجودة، ولا تحذف أو تعيد تسمية ملفات. تقرير `softs/last-sync.json` اختياري ويثبت نتيجة التشغيل.
5. لو ظهر خطأ مصدر، اترك إدخالات manifest كما هي لذلك المصدر وسجّل الخطأ؛ السكربت يكمل بقية المصادر. لا تعِد تسمية أو تستبدل أي رابط مكسور من تلقاء نفسك.

السكربت نفسه لا يعمل commit أو push ولا يخزن أي بيانات دخول. تتولى المهمة المجدولة تشغيله مرة يوميًا ومراجعة الناتج ثم الاعتماد يدويًا من واجهة GitHub المحفوظة، بلا Personal Access Token.

## الاختبارات

شغّل `python3 scripts/test_update_softs_manifest.py`. تغطي الاختبارات إضافة ملف جديد دون تعديل القديم، عدم التكرار عند إعادة التشغيل، pagination، فشل مصدر مع استمرار مصادر أخرى، والبيانات الوصفية الناقصة.
