# candlemodel — Sadece mumlarla (OHLC) trend yönlü limit emir modeli

Model yalnızca **open / high / low / close** kullanır. İndikatör, hacim ya da haber kullanmaz.

| Kural | Uygulama |
|---|---|
| Trend | Her zaman **büyük zaman diliminde** belirlenir: swing high/low + yapı kırılımı (BOS). Kapanış son swing high'ın üstüne çıkarsa yükselen trend, son swing low'un altına inerse düşen trend. |
| Yön | Sadece trend yönünde işlem: trend yükselense **long**, düşense **short**. |
| Giriş | **Her zaman LIMIT emir** (market emir yok). İşlem zaman diliminde son itki bacağı (swing low → swing high) onaylanınca bacağın **%38.2 geri çekilmesine** limit emir verilir. |
| Stop Loss | Bacağın dibi (long) / tepesi (short) + 1 pip tampon. Tamamen mum high/low'una göre. |
| Take Profit | Giriş + 2 × risk (RR 2). |
| Risk | Her işlemde hesabın **%1**'i. Lot, stop mesafesine göre hesaplanır. |
| Emir yönetimi | Limit emir 20 mum geçerli. Dolmadan fiyat TP'ye giderse iptal edilir. Pozisyon en fazla 120 mum taşınır. Aynı paritede aynı anda tek emir/pozisyon. |
| "Geçmişte ne oldu" motoru | Her sinyalde son iki mumun tipi (7 sınıf), fiyatın son 20 mumdaki konumu, mum büyüklüğü ve küçük TF yapısı bir "durum" oluşturur. Motor, geçmişte aynı durumdan sonra açılan emirlerin sonucunu sayar: *"bu durum N kez oluştu, %X'i kârla kapandı, ortalama +Y R"*. |

Zaman dilimleri: işlem için **M15, M30, H1, H4, D1**; trend için bir üst TF (M15/M30 → H4, H1/H4 → D1, D1 → W1). En düşük 15 dk, en yüksek 1 hafta.

## Kurulum ve veri

```bash
pip install numpy pandas
# histdata.com 1 dakikalık (M1) BID verisi — son 4 yıl
for p in EURUSD USDCAD CADJPY; do
  tools/histdata_download.sh $p 2023 2025          # yıllık dosyalar
  tools/histdata_download.sh $p 2026 2026 1 11     # içinde bulunulan yıl aylık yayınlanır
done
```

## Kullanım

```bash
# Backtest (varsayılan: H4, trend D1, 3 parite, %1 risk)
python3 -m candlemodel backtest --tf H4
python3 -m candlemodel backtest --tf all                 # tüm zaman dilimlerini karşılaştır
python3 -m candlemodel backtest --tf H4 --rr 1.5 --risk-pct 0.5

# Güncel emir önerisi (bekleyen limit emir / açık pozisyon, lot hesabı, geçmiş istatistik)
python3 -m candlemodel signal --pair EURUSD --tf H4 --balance 10000

# Canlı kullanım: MT4/MT5'ten dışa aktarılmış M1..H4 CSV ile
python3 -m candlemodel signal --pair EURUSD --csv EURUSD_H1.csv --csv-offset 7
python3 -m pytest -q tests                                 # simülatör testleri
```

Tüm parametreler `candlemodel/config.py` içindeki `Params` sınıfındadır ve komut satırından
`--parametre-adi deger` ile değiştirilebilir.

## Backtest gerçekçiliği

* Sonuçlar 1 dakikalık veriyle hesaplanır (mum içi sıralama belirsizliği yok).
* histdata fiyatları BID'dir; ASK = BID + spread. Spread + komisyon: EURUSD 1.2, USDCAD 1.6, CADJPY 2.1 pip.
* Muhafazakâr kurallar: aynı dakikada hem SL hem TP'ye değerse SL sayılır; dolum dakikasında TP sayılmaz;
  boşluklu açılışta stop daha kötü fiyattan kapanır.
* İleriye bakma yok: trend, sinyal anında **kapanmış** son büyük TF mumundan; formasyon istatistiği sadece
  o ana kadar **sonuçlanmış** işlemlerden öğrenir.

## Sonuçlar (2023-01 → 2026-11, 3 parite, %1 risk, bileşik)

| İşlem TF / Trend TF | İşlem | Kazanma | Ort. R | Profit factor | Toplam getiri | Maks. düşüş |
|---|---|---|---|---|---|---|
| M15 / H4 | 1544 | %34 | -0.11 | 0.82 | **-%84** | -%87 |
| M30 / H4 | 848 | %34 | -0.07 | 0.89 | -%46 | -%50 |
| H1 / D1 | 505 | %35 | -0.03 | 0.95 | -%18 | -%43 |
| **H4 / D1** | **138** | **%46** | **+0.18** | **1.35** | **+%27** | **-%6.5** |
| D1 / W1 | 21 | %33 | -0.30 | 0.55 | -%6 | -%7 |

H4 yıllara göre: 2023 +1.6R · 2024 +14.4R · 2025 +1.7R · 2026 +7.6R (4 yılın 4'ü artıda).
Parite bazında: EURUSD +%7.5, USDCAD +%6.3, CADJPY +%11.4.

### Dürüst değerlendirme — mutlaka okuyun

1. **Kazanç garantisi yok.** H4 sonucu pozitif ama istatistiksel olarak kesin değil: 138 işlemde t-değeri
   **1.60** (anlamlılık için ~2+ gerekir). Bootstrap'e göre bir yılı zararla kapatma ihtimali **~%22**,
   kötü bir yıl (%5 ihtimal) yaklaşık **-%6.6**. Arka arkaya 7 kayıp yaşandı.
2. **Formasyon-olasılık filtresi örneklem dışında işe yaramadı.** Geçmişte iyi görünen mum
   formasyonlarını seçmek, sonraki dönemde *filtresizden daha kötü* sonuç verdi (formasyonların
   kenarı kalıcı değil). Bu yüzden filtre varsayılan olarak **kapalı** (`--use-pattern-filter true` ile
   açılabilir); motor her sinyalde "geçmişte bu durumda ne oldu" istatistiğini **bilgi amaçlı** gösterir.
3. **Asıl kenarı büyük TF trendi sağlıyor.** Aynı kurulumda trend yönündeki işlemler +0.09…+0.19R,
   trende ters olanlar -0.60…0.00R getirdi. Maliyet 2 katına çıksa da H4 sonucu neredeyse değişmiyor.
4. **Düşük zaman dilimleri zarar ediyor.** M15–H1'de stoplar dar, maliyet riskin %10–15'i; kenar yok.
5. **Seçim yanlılığı:** H4 + %38.2 ayarı birçok kombinasyon arasından seçildi ve seçim sırasında
   2025–2026 verisine de bakıldı. Bu nedenle gerçek beklenti yukarıdaki tablodan **düşük** olabilir.
   Gerçek parayla kullanmadan önce en az 3–6 ay **demo hesapta ileriye dönük test** önerilir.

## Araştırma günlüğü (dürüst özet)

Hepsi 2023-01 → 2026-11, 1 dakikalık veriyle, spread + komisyon dahil, %1 risk.

| # | Fikir | Geliştirme sonucu | Örneklem dışı sonuç | Karar |
|---|---|---|---|---|
| 1 | H4 fib %38.2 geri çekilme, D1 trend yönünde (`backtest`) | 3 parite: +0.18R, +%27 | 12 yeni parite: 3/12 kârlı, ort. **-0.12R** | ❌ şans |
| 2 | Mum formasyonu olasılık filtresi | — | filtresizden kötü | ❌ |
| 3 | %0.5 dönüşlerin sebepleri (`reversals`) | önceki gün H/L avı + yeni uç + H1 onay: dönüş ihtimali %2.9 → %21.5 | (geriye bakarak ölçüldü) | → 5'te test edildi |
| 4 | "Şu mumun şu seviyesine temas" hipotezleri (`hypotheses`), 106.914 temas | 327 hipotez | dönemler arası korelasyon **-0.11**; ortalama %28.2 ≈ rastgele %28.6 | ❌ |
| 5a | Önceki GÜN avı + H1 onay, gerçek zamanlı limit emir (`sweep --ltf H1 --ref D1`) | EURUSD: +0.14R | 14 parite: **-0.02…-0.07R** (maliyetsiz ~+0.10R, maliyet ~0.12R) | ❌ |
| 5b | Önceki HAFTA avı + H4 onay, trende ters (`sweep`) | 15 parite: +0.09R, 1.3 işlem/hafta, dönemler tutarsız | **kilitli 8 parite: +0.01R, 4/8 kârlı** | ❌ başabaş |

Sonuç: sadece OHLC ile denenen kuralların hiçbiri, maliyetler sonrası, hiç görmediği paritelerde
kalıcı kazanç göstermedi. Geriye dönük "sebep" bulmak kolay (her dönüşte ortanca 3 mum seviyesi var),
ama aynı yapılar dönüş olmayan yerlerde de aynı sıklıkta görülüyor.
