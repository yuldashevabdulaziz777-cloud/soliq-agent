# Soliq agenti

O‘zbekiston korxonalari uchun bitta GitHub Copilot agenti. Savolga mos LexUZ hujjatini topadi, kerakli sanadagi tahrirni tekshiradi va kelgusida e’lon qilingan o‘zgarishlarni ko‘rsatadi. Korxonaga ta’sirini tushuntirishda operatsiya sanasi, hisobot davri va qo‘llanadigan hisob standarti hisobga olinadi.

## Qidiruv va kelgusi ta’sir

Python 3.11+ va SQLite FTS5 kerak. Quyidagi buyruqlar model yoki API kalitisiz ishlaydi.

```sh
python3 soliq.py search "Yillik mehnat ta’tili necha kun?" --date 2026-12-03
python3 soliq.py search "Yuridik shaxsning mol-mulk solig‘i qanday hisoblanadi?" --date 2026-12-03
python3 soliq.py outlook "Hisob siyosati va moliyaviy hisobot qoidalari" \
  --date 2026-12-03 --as-of 2026-12-03 --through 2027-01-01
python3 soliq.py changes --as-of 2026-12-03 --section 239
python3 soliq.py coverage
```

- `search` tanlangan sana uchun atrofi bilan birga tegishli manba parchalarini chiqaradi. `--source corpus` katalog bo‘yicha keng qidiradi va manba uchun `--limit`ni qo‘llaydi. `show` buyrug‘ida natijadagi `source_id` va `section_id`dan foydalaniladi.
- `outlook` bazaviy qoida, LexUZda e’lon qilingan kelgusi o‘zgarish, rejalashtirilgan sanadagi tahrir va rasmiy loyiha ma’lumotlarini qaytaradi. `--as-of` — LexUZ va portal tekshirilgan Toshkent sanasi. Boshqa sanadagi tarixiy prognozga tegishli snapshot yetishmasa, natija buni ko‘rsatadi.
- `source_coverage` va `unavailable_editions` orqali har bir manbaning kuzatuv sanasi va yetishmayotgan tahrirlari ko‘rinadi. Hujjatni bekor qiladigan qaror e’lon qilingan bo‘lsa, `rules_at_target` tegishli sanada bekor bo‘lishini ko‘rsatadi.
- Loyiha oqibatini tushuntirishdan oldin uning matni tekshiriladi. Adliya portalining muhokamasi yakunlangani yoki loyiha jarayonida tasdiqlangani haqidagi belgisi LexUZ orqali mustaqil tekshiriladi. E’lon qilinadigan yakuniy matn yoki kuchga kirish sanasi tasdiqlanmaguncha u shartli ssenariy hisoblanadi.

## Qamrov

Katalogga Soliq, Mehnat, Bojxona va Fuqarolik kodekslari, buxgalteriya hisobi, audit, valyuta va MChJ qonunlari, soliq va moliyaviy hisobot, EHF, QQS, onlayn kassa, BHMS va MHMS hujjatlari kiritilgan. Katalogdagi aniq hujjatlar, tahrirlar va havolalar `python3 soliq.py coverage` natijasida ko‘rinadi. Idoraviy, tarmoq va hududiy qoidalar, ayrim ilovalar va oldingi tahrirlarning qamrovi hujjatga qarab farq qiladi. Portal qamrovi tanlangan qidiruv so‘zlari va rasmiy portal qaytargan natijalar bilan cheklangan.

O‘zbekistonda tan olingan MHXS reyestridagi 61 ta rasmiy ZIP ilovani topish va yuklash mumkin. DOCX fayllaridan matn ajratiladi. Eski DOC formatidagi ilova uchun rasmiy fayl havolasi qaytariladi.

```sh
python3 soliq.py search "IFRS 15" --source ifrs_registry --date 2026-12-03
python3 tools/ifrs_annex.py --date 2026-12-03 --paragraph 31 -- -8642639
python3 tools/ifrs_annex.py --all --date 2026-12-03
```

## Copilot va yangilanish

Copilot CLI kirilgan mahalliy repoda:

```sh
copilot --agent soliq --prompt "Hisob siyosati va moliyaviy hisobot 2027-yil 1-yanvarda qanday o‘zgaradi? Korxona nimani tekshirishi kerak? LexUZ havolalarini ko‘rsat."
```

Agent profili `.github/agents/soliq.agent.md` faylida. Unda hisob tafsilotlarini aniqlash, tasdiqlangan norma bilan loyihani ajratish va manbaga havola berish qoidalari bor. [Copilot CLI agentlari](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/create-custom-agents-for-cli)

```sh
python3 tools/refresh.py
python3 tools/import_lexuz.py soliq --date 2025-07-01
python3 tools/import_lexuz.py labor --since 2026-01-01
python3 tools/discover_lexuz.py accounting soliq reform
python3 tools/project_portal.py "asosiy vositalar"
python3 -m unittest discover -s tests -v
```

`refresh` ma’lum LexUZ hujjatlarining joriy va e’lon qilingan kelgusi tahrirlarini hamda Adliya portalidan loyiha qidiruvi natijalarini yangilaydi. Manba yuklanmasa, uning oldingi nusxasi va oxirgi tekshiruv sanasi saqlanadi. `discover_lexuz` katalogga qo‘shilishi mumkin bo‘lgan qo‘shimcha hujjatlarni rasmiy bog‘lanishlardan topadi. Bu yozuv hujjat matni tekshirilmaguncha qidiruv reyestrida faqat nomzod bo‘lib turadi. Tekshirilgan yangi hujjatni `python3 tools/add_document.py MANBA -- HUJJAT_RAQAMI` orqali qo‘shish mumkin. Bandlar yoki mavzular bo‘yicha qidiruv ehtiyojiga qarab katalogga `--topic` bilan mavzular beriladi.

GitHub Actions jadvali har kuni yangilanish topshirig‘ini ishga tushiradi va manbalar nusxasi, xatolar hamda nomzod hujjatlar hisobotini artifact sifatida saqlaydi. Jadval repo GitHub’da bo‘lganda ishlaydi. Mahalliy qidiruv bazasini `refresh` buyrug‘i yoki tasdiqlangan artifact orqali yangilash mumkin.

[LexUZ](https://lex.uz) · [O‘zbekistonda tan olingan MHXS](https://lex.uz/docs/-6312360) · [Adliya loyihalar portali](https://regulation.adliya.uz/project)

## Korxona profili va tekshiriladigan hisoblar

Korxona ma’lumotlarini Git tomonidan kuzatilmaydigan `private/company.json` faylida saqlash mumkin. Faqat kerakli maydonlarni kiriting.

```json
{
  "legal_entity": true,
  "vat_registered": true,
  "tax_regime": "profit",
  "reporting_standard": "BHMS",
  "has_employees": true,
  "region": "Toshkent",
  "watch": ["vat", "property"]
}
```

| Hisob turi | Kiritiladigan ma’lumot | Qo‘llanish doirasi |
| --- | --- | --- |
| `property` | `month_end_values` (12 ta), `area_m2`, `verified_minimum_per_m2` | Yuridik shaxsning bitta odatiy soliq solinadigan binosi, to‘liq yil. Mahalliy koeffitsiyent hisobga olingan minimumni kiritish kerak. |
| `vat` | `price`, `vat_included` | Bitta odatiy soliq solinadigan realizatsiya. Kirim QQS va deklaratsiya yakuni bu hisobga kirmaydi. |
| `turnover` | `taxable_base` | Umumiy stavkaga tushadigan tasdiqlangan soliq bazasi. |
| `profit` | `taxable_base` | Umumiy stavkaga tushadigan tasdiqlangan soliqqa tortiladigan foyda. |
| `income` | `taxable_base`, `resident_employee_confirmed` | Rezident xodimning umumiy stavkaga tushadigan ish haqi bazasidan JShDS. |
| `social` | `taxable_base` | Ish beruvchining umumiy stavkaga tushadigan ijtimoiy soliq bazasi. |
| `leave` | `verified_average_daily_pay`, `verified_paid_days` | Mehnat kodeksiga binoan oldindan aniqlangan kunlik ish haqi va to‘lanadigan kunlardan ta’til haqi. |
| `depreciation` | `cost`, `residual_value`, `life_years` | 5-son BHMS bo‘yicha to‘g‘ri chiziqli usulda to‘liq yillik buxgalteriya amortizatsiyasi. Soliq amortizatsiyasi va qisman davr hisobini alohida ko‘rib chiqing. |

`private/case.json` uchun misol:

```json
{
  "standard_case_confirmed": true,
  "price": "1120000",
  "vat_included": true
}
```

```sh
python3 -m tools.calculate vat --input private/case.json --date 2026-12-03
python3 -m tools.company_calendar --as-of 2026-12-03 --through 2027-01-01
```

`standard_case_confirmed` kiritilgan holat umumiy qoidaga tushishi va tegishli istisnolar tekshirilganini bildiradi. `--through` bilan kelgusi sanani ko‘rsating. `compare_same_inputs: true` soliq bazasi, korxona maqomi, mahalliy minimum va boshqa parametrlar o‘zgarmaydi degan ssenariy uchun ishlatiladi. Tegishli huquqiy shart o‘zgargan bo‘lsa, natija o‘zgarishni va manbasini ko‘rsatadi, puldagi farq esa qayta tekshirilgach hisoblanadi.
