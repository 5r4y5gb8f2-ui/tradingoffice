# Hipotez üretimi ve dürüst test

## Hipotez nedir?

Bir hipotez = **(karar anı T) + (1-3 koşulun VE'si) + (çıkış kuralı)**.

Örnek: "Lansmandan 60 sn sonra tekil alıcı ≥ 25 VE top10 payı ≤ %30 VE dev hiç satmamışsa al; 2x'te kâr al, %40 düşüşte stop, en geç 10 dk'da çık."

## Kaç tane?

- 45 özellik × 9 eşik (eğitim verisinin %10...%90 dilimleri) × 2 yön ≈ 600-800 koşul
- 60 çıkış kuralı (kâr al 1,5/2/3/5x veya yok × stop %40/%60 × süre 5/10/20 dk × takip eden stop var/yok)
- 4 karar anı (30, 60, 120, 300 sn)
- Tekli + bütün ikili kombinasyonlar (en iyi 400 koşul arasında) + en iyi 300 ikiliden üçlüye genişletme

Sentetik 3.000 tokenlik testte **çalışma başına ~48 milyon hipotez** test edildi (yaklaşık 1 dakika). Gerçek veride sayı benzer.

## Özellik aileleri (lab/dataset.py)

| Aile | Özellikler |
|---|---|
| Dev / yaratıcı | dev alım SOL ve arz payı, dev satış oranı, dev geçmiş lansman ve başarı sayısı |
| Emir akışı | işlem/alım/satım sayısı, alım oranı, alım/satım SOL, net akış, tekil alıcı/satıcı, trader başına işlem (wash), ortalama/maks alım, küçük alım (bot tozu) payı, son 30 sn akışı ve satış payı, son işlemden beri geçen süre |
| Curve / fiyat | bonding curve ilerlemesi, market cap, lansmandan beri getiri, zirveden düşüş, ilerleme hızı ve ivmesi |
| Holder | top1/top5/top10 payı, holder sayısı, ilk 2 sn bundle payı, ilk 5 sn alım sayısı |
| Cüzdanlar | geçmişte ≥2 kazananda erken olan "akıllı" cüzdan sayısı, bot cüzdan payı (sadece geçmiş veriden) |
| Metadata | twitter/telegram/site, açıklama uzunluğu, isim/ticker uzunluğu, büyük harf |
| Rejim | UTC saat, son 10 dk lansman sayısı |

Eklenecekler: RugCheck skoru, Raydium/Meteora lansmanları, migrasyon sonrası fiyat yolu (GeckoTerminal), X/Telegram aktivitesi, LLM anlatı skoru, SOL fiyat trendi, DexScreener boost.

## Neden çoğu "keşif" sahtedir ve biz nasıl eliyoruz

48 milyon kural denerseniz binlercesi şans eseri harika görünür. Literatürde de bu oldu: bir pump.fun modeli eğitim döneminde AUROC 0,86, sonraki iki haftada 0,46 verdi. Bu yüzden:

1. **Zaman bölmeli ayrım**: eğitim %60 | doğrulama %20 | test %20, aralarında 30 dk boşluk (embargo).
2. **Eşikler sadece eğitim verisinden** alınır.
3. **Geleceğe bakma yok**: T anındaki özellik sadece T'ye kadarki işlemleri görür (birim testi var). Cüzdan/dev geçmişi sadece takip penceresi kapanmış tokenlerden gelir.
4. **Gerçekçi maliyet**: %1,25 işlem ücreti iki yönde, 0,002 SOL öncelik/Jito ücreti, bonding curve üzerinde kendi fiyat etkimiz, 1,5 sn giriş/çıkış gecikmesi. Migrasyonda çıkmış sayılırız.
5. **Sıfır hipotezi = "her tokeni almaktan iyi değil"**. Kuralın seçtiği tokenler, hepsini almaktan daha iyi olmalı.
6. **Benjamini-Hochberg FDR** denenen bütün hipotez sayısı üzerinden.
7. **Şişman kuyruk kontrolü**: en iyi %2 işlem çıkarılınca da kârlı olmalı (tek bir 100x şansını eler).
8. Doğrulamada pozitif olanlardan en iyi 10'u **test setinde sadece bir kez** ölçülür; Bonferroni (p < 0,005) ile seçtiği tokenlerin reddettiklerinden daha iyi olduğu gösterilmeli.
9. **Plasebo testi**: sonuçlar tokenler arasında karıştırılıp aynı arama yapılır. Sentetik veride plasebo **0** kural geçirdi; gerçek veride de 0 olmalı, yoksa sonuçlara güvenilmez.

Sadece 8. adımı geçen kurallar "kanıt" sayılır ve Strateji Ajanı'na yüklenir.

## Bilinen sınırlar

- Sadece pump.fun bonding curve aşaması (şimdilik). Migrasyon sonrası büyük yükselişler ölçülmüyor.
- Tek bir kayıt dönemi tek bir piyasa rejimidir. Bir kural birkaç farklı günde/haftada tutmalı.
- Gerçek dolum, MEV ve sandviç saldırıları simülasyondan kötü olabilir.
- Memecoinlerin büyük çoğunluğu sıfıra gider; "her şeyi al" stratejisinin beklenen getirisi negatiftir.
