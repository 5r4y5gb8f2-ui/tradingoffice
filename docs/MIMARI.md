# Çok ajanlı mimari: süzgeçler ve tek karar mercii

Her ajanın tek bir görevi var. Yeni token bütün süzgeçlerden geçer, en sonda **Karar Ajanı** bütün çıktılara bakıp "al / alma" der. Alındıktan sonra **Çıkış Ajanı** her işlemde "sat / tut" kararı verir. Kod: `lab/agents.py`.

```
                 ┌──────────────────────── VERİ KATMANI ────────────────────────┐
 PumpPortal WS ─▶│ Tarayıcı (Scanner)  : her yeni token + ilk dakikaların işlemleri │
 Helius/gRPC   ─▶│ Zenginleştirici     : metadata, sosyal linkler, RugCheck, RPC     │
 DexScreener   ─▶│ Özellik Çıkarıcı    : T=30/60/120/300 sn'de 45 özellik (geleceğe   │
                 │                       bakmadan, sadece o ana kadarki veriyle)     │
                 └──────────────────────────────┬───────────────────────────────────┘
                                                ▼
   ┌──────────── SÜZGEÇ AJANLARI (her biri skor 0-1 + gerekirse VETO + gerekçe) ────────────┐
   │ 1 Güvenlik     : mint/freeze authority, RugCheck, dev satışı, ilk 2 sn bundle payı      │
   │ 2 Dev Cüzdanı  : dev'in geçmiş lansman sayısı ve başarısı (seri rugger tespiti)        │
   │ 3 Holder       : top1/top5/top10 payı, holder sayısı                                    │
   │ 4 Akış (Flow)  : tekil alıcı, alım/satım oranı, net SOL akışı, wash trade şüphesi        │
   │ 5 Momentum     : bonding curve hızı, ivmesi, zirveden düşüş                            │
   │ 6 Sosyal       : twitter/telegram/site, açıklama (ileride X/Telegram + LLM anlatı skoru)│
   │ 7 Akıllı Para  : geçmiş kazananlarda erken olan cüzdanlar, bot payı                     │
   │ 8 Piyasa Rejimi: son 10 dk lansman sayısı (piyasa sıcaklığı)                           │
   │ 9 Strateji     : SADECE örneklem dışı testi geçmiş hipotez kuralları                    │
   └──────────────────────────────┬──────────────────────────────────────────────────────────┘
                                  ▼
             ┌──────── KARAR AJANI (son merci) ────────┐
             │ herhangi bir VETO → ALMA                 │
             │ ağırlıklı skor ≥ eşik VE doğrulanmış     │
             │ strateji eşleşmesi → AL                  │
             │ Risk Ajanı: pozisyon boyutu, max açık    │
             │ pozisyon, günlük zarar limiti            │
             └──────────────┬──────────────────────────┘
                            ▼
              Yürütücü: ŞU AN SADECE KAĞIT ÜSTÜ (paper)
                            ▼
             ┌──────── ÇIKIŞ AJANI (her işlemde) ───────┐
             │ stop-loss, kısmi kâr al, takip eden stop, │
             │ süre stopu, dev sattı, satış baskısı,     │
             │ migrasyon öncesi çıkış                    │
             └──────────────────────────────────────────┘

   ARAŞTIRMA DÖNGÜSÜ (çevrimdışı, sürekli):
   Kayıtçı → Veri seti → Hipotez Üretici (milyonlarca kural) → Backtester (maliyetli,
   gecikmeli simülasyon) → İstatistik Hakemi (FDR + plasebo + zaman bölmeli test)
   → geçen kurallar Strateji Ajanı'na yüklenir
```

## Tasarım kararları

- **Veto her şeyden önce gelir.** Bir ajanın veto etmesi yeterli. Memecoinlerde tek bir rug her şeyi siler.
- **Strateji Ajanı zorunlu.** Doğrulanmış kural yoksa Karar Ajanı varsayılan eşiklerle karar verir, ama bu eşikler kanıt değil başlangıç tahminidir. Doğrulanmış kurallar oluşunca `require_strategy=True` ile sadece onlar eşleşirse alım yapılır.
- **Ajanlar deterministik ve hızlı.** Saniyede onlarca lansman var, bu yüzden süzgeçler kural tabanlı. LLM (Claude) ancak süzgeçlerden geçen az sayıdaki aday için anlatı/sosyal değerlendirmesi yapan ayrı bir ajan olarak eklenmeli (gecikme 1-3 sn).
- **Canlı yürütücü yok.** Gerçek para veya cüzdan bağlantısı için ayrıca açık onay gerekir. Canlıya geçmeden önce: (1) örneklem dışı geçen kural, (2) en az birkaç gün canlı kağıt üstü işlem, (3) Jupiter/Jito ile gerçek gecikme ve slippage ölçümü, (4) küçük ve kaybedilebilir bir bütçe.

## Ajanları LLM ile çoğaltmak (sonraki adım)

Araştırma tarafında birden fazla Claude ajanı paralel çalışabilir: biri yeni veri kaynağı entegre eder, biri yeni özellik fikirleri üretir (ör. isim/ticker semantiği, meme anlatısı, saat dilimi), biri Dune/Bitquery'den geçmiş backfill yapar, biri sonuçları denetler. Hepsinin çıktısı aynı istatistik hakeminden geçer; hakem gevşetilmez.
