# Veri kaynakları, araçlar ve literatür

Durum: 29 Kasım 2026. "Kullanım" sütunu bu repoda nasıl kullanıldığını ya da kullanılacağını söyler.

## 1. Gerçek zamanlı yeni token akışı (en önemli katman)

| Kaynak | Ne verir | Ücret / anahtar | Kullanım |
|---|---|---|---|
| **PumpPortal WebSocket** `wss://pumpportal.fun/api/data` | pump.fun'da her yeni token (create), her alım/satım (cüzdan, SOL, token, bonding curve rezervleri, yeni bakiye), migrasyon | Ücretsiz veri akışı | `lab/recorder.py` ana kaynak. Tek bağlantı kuralına uyuyoruz |
| **Helius** (RPC, Webhooks, LaserStream/gRPC, DAS API) | Ham Solana işlemleri, token metadata, holder listesi, gerçek zamanlı akış | Ücretsiz katman + ücretli | Raydium/Meteora lansmanları ve geçmiş backfill için sonraki adım |
| **Yellowstone gRPC / Geyser** (Triton, Shyft, QuickNode, Chainstack) | En düşük gecikmeli blok/işlem akışı | Ücretli | Sadece canlı işleme geçilirse gecikme için gerekli |
| **Bitquery** (GraphQL + streaming) | pump.fun / Raydium / Meteora DEX trades, geçmiş sorgular | Ücretsiz deneme, sonra ücretli | Geçmiş pump.fun işlemlerini toplu çekmek için en pratik yol |
| **Shyft / SolanaTracker / Moralis Solana API** | Yeni pool, OHLCV, holder, trending | Ücretsiz katman | Alternatif / yedek |

## 2. Fiyat, likidite, pair verisi

| Kaynak | Ne verir | Not |
|---|---|---|
| **DexScreener API** | Pair fiyatı, FDV, likidite, hacim, txns, sosyal linkler; `tokens/v1/solana/{30 mint}` | Ücretsiz, ~300 istek/dk. Kayıt sonunda sonuç fotoğrafı için kullanıyoruz. `token-profiles/latest` sadece **ücretli profil açanları** listeler, seçilim yanlılığı vardır |
| **GeckoTerminal API** | `networks/solana/new_pools`, pool OHLCV (dakikalık) | Ücretsiz, ~30 istek/dk. Migrasyon sonrası fiyat yolu için iyi |
| **Birdeye** | Token overview, security, holder, trade, OHLCV, "new listing" | Anahtar gerekir, ücretsiz katman sınırlı |
| **Jupiter** (`lite-api.jup.ag` tokens v2, price, quote) | Fiyat, rota, gerçekçi slippage teklifi, "recent" tokenler, organik skor | Ücretsiz. Canlı işlemde gerçek slippage ölçümü için kullanılmalı |
| **CoinGecko / GeckoTerminal Pro** | Trend, kategori, piyasa rejimi | Ücretli katmanlar |

## 3. Güvenlik / rug filtreleri

| Kaynak | Ne verir |
|---|---|
| **RugCheck** `api.rugcheck.xyz` | Risk skoru, mint/freeze authority, LP kilidi, top holder, insider ağları |
| **Solana RPC** `getAccountInfo` / `getTokenLargestAccounts` | Mint & freeze authority, en büyük hesaplar, kendimiz doğrulamak için |
| **GoPlus / De.Fi / TokenSniffer** benzeri | Honeypot, vergi, sahiplik kontrolleri |
| **Bubblemaps** | Holder kümeleri ve bağlantılı cüzdanlar (bundle tespiti) |

Not: pump.fun tokenlerinde mint ve freeze authority program tarafından kapatılır ve bonding curve aşamasında likidite çekilemez. Asıl riskler dev / insider satışı, bundle (aynı blokta çoklu cüzdan) ve migrasyon sonrası dump'tır. Raydium, Meteora (DBC / DLMM) ve LaunchLab lansmanlarında authority ve LP kilidi kontrolü zorunludur.

## 4. Akıllı para ve cüzdan analizi

| Kaynak | Not |
|---|---|
| **GMGN.ai** | Smart money, KOL, sniper, insider etiketleri, dev geçmişi. Resmi açık API yok, web/telegram odaklı |
| **Cielo, Nansen, Arkham** | Cüzdan takibi ve etiketleri (çoğu ücretli) |
| **Kendi etiketlerimiz** | `lab/dataset.py` geçmiş kazananlarda erken alan cüzdanları **sadece geçmiş veriden** "smart" sayar, 50+ tokende işlem yapanları "bot" sayar |

## 5. Toplu geçmiş veri (backtest için)

| Kaynak | Not |
|---|---|
| **Dune** | `pumpdotfun_solana.*`, `dex_solana.trades` tabloları; SQL ile aylarca geçmiş. API anahtarı gerekir |
| **Flipside** | Solana ez_dex_swaps vb., ücretsiz SQL |
| **Bitquery** | GraphQL ile geçmiş pump.fun create/trade |
| **Google BigQuery Solana public dataset** | Ham işlemler, büyük ölçek |

Önemli: geçmiş veri setlerinde sadece "hayatta kalan" tokenlere bakmak sonucu bozar. Bu repo bu yüzden **her lansmanı t0 anında** kaydediyor.

## 6. Sosyal sinyaller

X (Twitter) API (pahalı), Telegram kanalları, pump.fun yorumları ve canlı yayınları, DexScreener "boost" ve ücretli profil (boost'lar reklamdır, sinyal olarak test edilmeli). Token metadata'sındaki twitter/telegram/website alanları `recorder.py` ile kaydediliyor.

## 7. Akademik çalışmalar (okunanlar)

1. **Marino ve ark., "Predicting the success of new crypto-tokens: the Pump.fun case"** (arXiv 2602.14860). Eylül 2025, 655.770 token. Mezuniyet oranı yaklaşık %0,63. En bilgilendirici tek değişken: bonding curve'ün belli bir seviyesine ulaşmak için gereken **swap sayısı**. Bot payı ve başarılı trader varlığı da anlamlı. Ücretleri hesaba katmadıklarını kendileri söylüyor. https://arxiv.org/abs/2602.14860
2. **Kamat, "Auditing Collector-Generated Graduation Labels on Pump.fun"** (arXiv 2607.02823) ve Brave New Coin yazısı. 15 günde eğitilen model AUROC 0,86, sonraki 14 günde **0,46** (yazı-tura altı). Sebep: döneme özgü bir takvim değişkeni ve etiket hatası. Bu repo bu yüzden zaman bölmeli test ve plasebo testi yapıyor. https://arxiv.org/abs/2607.02823 , https://bravenewcoin.com/insights/what-auditing-832941-pump-fun-launches-taught-me-about-memecoin-success
3. **Li ve ark., "Catching the Rug: Early Prediction of Fraudulent Memecoins on Solana"** (arXiv 2608.20271). 6,4 milyon token. İlk 5 dakikadaki işlem sayısı, alım/satım oranları, tekil alıcı/satıcı, ilk 3 bloktaki fiyat değişimi ile 1 saatlik rug tahmini. XGBoost MCC ≈ 0,36-0,39; Raydium'dan pump.fun'a transfer çalışmıyor. Yazarlar "gerçek kullanım için yeterli değil" diyor. https://arxiv.org/pdf/2608.20271
4. **Chen ve ark., "SolRugDetector"** (arXiv 2603.24625). 100.063 token (Orca, Raydium, Meteora, 2025 H1), %76'sı rug olarak işaretlendi. En güçlü sinyal 24 saatlik işlem oranı. https://arxiv.org/html/2603.24625v1
5. Piyasa istatistikleri: CoinGecko'ya göre pump.fun tokenlerinin yalnızca ~%5'i 90 günü görüyor; 2026'da mezuniyet oranının %0,26'ya düştüğü raporlanıyor (DEXTools haberi, doğrulanmadı). https://cryptobriefing.com/pump-fun-token-survival-rate-study/ , https://www.dextools.io/news/pump-fun-graduation-collapse-solana-fees-2026

## 8. Açık kaynak botlar (incelemeye değer)

- `chainstacklabs/pumpfun-bonkfun-bot` — iyi belgelenmiş, pump.fun ve bonk.fun alım/satım öğrenme botu: https://github.com/chainstacklabs/pumpfun-bonkfun-bot
- Diğer "sniper" repoları (ör. https://github.com/TreeCityWes/Pump-Fun-Trading-Bot-Solana). **Uyarı:** GitHub'daki pek çok "pump.fun sniper bot" reposu private key çalan zararlı kod içerir. Hiçbirini cüzdan anahtarıyla çalıştırmayın; bu repoda dışarıdan bot kodu yok.

## 9. Bu ortamdaki kısıt

Claude'un bulut oturumu kripto API'lerine erişemiyor. Veri toplama bu yüzden GitHub Actions'ta (`.github/workflows/collect.yml`) çalışıyor ve ham veri `data/raw/` altına commit ediliyor.
