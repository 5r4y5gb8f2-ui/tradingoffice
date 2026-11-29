# Trade Office Lab – Windows kurulumu

Program bilgisayarında arka planda 7/24 çalışır. pump.fun ve diğer platformlardaki (Meteora, PumpSwap, LaunchLab ...) yeni tokenleri kaydeder, ajanlarla **kağıt üstünde** (gerçek para olmadan) alım-satım kararı verir ve her gece topladığı verilerle yeniden eğitilir. Panel tarayıcıda açılır: http://127.0.0.1:8765 (yalnızca senin bilgisayarından erişilebilir).

> Gerçek para kullanılmaz ve cüzdan bağlanmaz. Canlı işlem ayrı bir adım; ancak senin açık onayınla ve kurallar birkaç gün boyunca örneklem dışı testleri geçtikten sonra eklenir.

## 1. İndir
1. https://github.com/5r4y5gb8f2-ui/tradingoffice adresini aç.
2. Dal (branch) menüsünden `claude/project-thread-dns6u3` dalını seç.
3. **Code → Download ZIP** ile indir ve örneğin `C:\TradeOfficeLab-app` klasörüne çıkar. Bulutta toplanan veriler de bu dosyanın içinde gelir.

## 2. Kur (bir kez)
`windows\1_KUR.bat` dosyasına çift tıkla.
- Python yoksa winget ile Python 3.12'yi kurar. Bu durumda pencere kapanınca `1_KUR.bat`'ı bir kez daha çalıştır.
- Gerekli paketleri kurar, buluttaki verileri `%USERPROFILE%\TradeOfficeLab` klasörüne kopyalar ve masaüstüne **Trade Office Lab** kısayolu ekler.
- Windows "bilinmeyen yayıncı" uyarısı verirse: **Ek bilgi → Yine de çalıştır**.

## 3. Başlat
Masaüstündeki **Trade Office Lab** kısayoluna tıkla. Panel birkaç saniye içinde tarayıcıda açılır. Program zaten çalışıyorsa kısayol yalnızca paneli açar.

## 4. 7/24 çalışma
- `windows\3_OTOMATIK_BASLAT_AC.bat`: Windows her açıldığında program arka planda (pencere açmadan) başlar.
- `windows\5_UYKUYU_KAPAT.bat`: bilgisayar prizdeyken uykuya geçmez. Uykuda kayıt durur.
- `windows\4_OTOMATIK_BASLAT_KAPAT.bat`: otomatik başlatmayı kapatır.
- `windows\DURDUR.bat`: çalışan programı durdurur.

## Veriler nerede?
`%USERPROFILE%\TradeOfficeLab` klasöründe:
- `data\raw`, `data\raw_pools`: ham kayıtlar (6 saatlik parçalar, gzip).
- `reports\daily`: her gecenin walk-forward ve plasebo raporu.
- `lab.sqlite`: kararlar ve kağıt işlemler.
- `settings.json`: ayarlar (panelden de değiştirilebilir).
- `app.log`: hata kaydı. Bir sorun olursa bu dosyayı gönder.

Günde yaklaşık 100–300 MB veri birikir. Panelde boş disk alanı görünür.

## İsteğe bağlı hızlandırma
Ücretsiz modda işlemler GeckoTerminal'den birkaç dakikada bir çekilir, bu yüzden karar ilk ~5. dakikada verilir. Daha erken karar için **Ayarlar** sekmesine şunlardan birini girebilirsin:
- PumpPortal API anahtarı: canlı işlem akışı sağlar. Anahtarın içinde ~0.02 SOL bulunması gerekir.
- Özel bir Solana RPC adresi (Helius, QuickNode vb.).

## Güncelleme
Yeni sürümü aynı şekilde indirip aynı klasörün üzerine çıkar ve `1_KUR.bat`'ı tekrar çalıştır. Verilerin `%USERPROFILE%\TradeOfficeLab` klasöründe kalır.
