# tradingoffice

Solana'da (pump.fun) yeni çıkan tokenlerin neden yükseldiğini araştırmak, bu şartları yakalayan kuralları milyonlarca hipotez arasından bulmak ve sadece **örneklem dışı testi geçen** kuralları çok ajanlı bir karar hattında kağıt üstü denemek için araştırma laboratuvarı.

> Gerçek para ile işlem ve cüzdan bağlantısı yok. Memecoinlerin büyük çoğunluğu sıfıra gider.

- `trade-office.html` — önceki demo arayüz (PumpPortal canlı akışı)
- `lab/recorder.py` — her yeni tokeni lansman anında + ilk 30 dk işlemlerini kaydeder (hayatta kalma yanlılığı yok)
- `lab/dataset.py` — geleceğe bakmayan 45 özellik ve maliyetli/gecikmeli işlem simülasyonu
- `lab/search.py` — hipotez üretici + FDR + zaman bölmeli test
- `lab/agents.py` — süzgeç ajanları, Karar Ajanı, Risk Ajanı, Çıkış Ajanı
- `docs/` — [kaynaklar](docs/KAYNAKLAR.md), [mimari](docs/MIMARI.md), [hipotezler](docs/HIPOTEZLER.md), [sonuçlar](docs/SONUCLAR.md)

## Çalıştırma

```bash
pip install -r requirements.txt
python -m lab.cli record --minutes 60            # canlı kayıt (internet gerekir)
python -m lab.cli build  --raw data/raw          # veri seti
python -m lab.cli search --dataset data/dataset.parquet --out reports/search.json
python -m lab.cli search --dataset data/dataset.parquet --out reports/placebo.json --placebo
python -m lab.cli paper  --dataset data/dataset.parquet --rules reports/search.json
python -m pytest -q tests
```

GitHub Actions: `collect/trigger.txt` ilk satırındaki dakika kadar kayıt yapar ve veriyi `data/raw/` altına commit eder.

## Windows programı
Kurulum: [docs/WINDOWS_KURULUM.md](docs/WINDOWS_KURULUM.md) (çift tıkla kur, 7/24 arka planda çalışır, panel http://127.0.0.1:8765).
