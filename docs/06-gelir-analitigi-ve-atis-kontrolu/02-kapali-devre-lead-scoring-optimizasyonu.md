# 6.2. Kapalı Devre Lead Scoring Optimizasyonu (Closed-Loop ML Telemetry)

> *"Pazarlama ve satış ekiplerinin toplantı odasında oturup 'Fiyatlandırma sayfasına bakan +15 puan, VP unvanı +20 puan, e-posta açan +5 puan' diye belirlediği statik puanlama tabloları bilimsel değil, kurumsallaşmış tahmindir. Gerçek puanlama, CRM'deki `Closed-Won` ve `Closed-Lost` telemetrisinden öğrenilen kalibre edilmiş bir dönüşüm olasılığıdır."*

---

## 1. Açık Döngüden Kapalı Kontrol Döngüsüne (Closed-Loop Control)

Statik puanlama sistemleri zamanla körelir: Pazar değişir, ürün yeni segmentlere açılır, eskiden güçlü olan bir sinyal (örneğin e-posta açılma oranı, Apple MPP yüzünden) tamamen gürültüye dönüşür.

**Kapalı Devre Lead Scoring (Closed-Loop Lead Scoring)**, GTM motorunu bir geri besleme kontrol sistemine dönüştürür:

```text
[Sinyal & Zenginleştirme Verisi] ──► [Feature Store (Point-in-Time)]
                                                │
                                                ▼
                                     [Skorlama Modeli: P(Won | X)]
                                     (Logistic Reg. / XGBoost + Calib.)
                                                │
                          ┌─────────────────────┼─────────────────────┐
                          ▼                     ▼                     ▼
                   [P >= 0.35: Tier 1]  [0.15..0.35: Tier 2]   [P < 0.15: Nurture]
                   (Derin RAG + AE)     (Otonom Outbound)      (Düşük Maliyet)
                          │                     │
                          └──────────┬──────────┘
                                     ▼
                       [CRM Sonuçları: Won / Lost]
                                     │
                                     ▼
                 [Drift İzleme & Haftalık Yeniden Eğitim (Retrain)]
                 (Ağırlıklar ve eşikler otomatik güncellenir)
```

---

## 2. Özellik Mühendisliği (Feature Engineering) ve Veri Sızıntısı Koruması

B2B lead scoring projelerinin %80'i model seçiminden değil, **zamansal veri sızıntısından (Data Leakage)** başarısız olur. Örneğin bir hesap satış süreci *sırasında* 50 çalışandan 120 çalışana büyümüş veya demo sonrasında 10 ürün kullanıcısı eklemişse, modelin eğitim verisinde **fırsatın yaratıldığı veya ilk temasın yapıldığı andaki (`as_of_ts`)** öznitelikler kullanılmalıdır (Point-in-Time Join).

### 2.1. Özellik Kategorileri

| Kategori | Örnek Özellikler | Mühendislik Dönüşümü |
| :--- | :--- | :--- |
| **Firmografik (Fit)** | Çalışan sayısı, yıllık gelir, sektör, ülke, büyüme hızı (6 aylık headcount $\Delta\%$) | Log-transform (`log1p(employees)`), Target/One-Hot Encoding |
| **Teknografik (Stack)** | Tamamlayıcı araç varlığı (`Snowflake`, `dbt`), rakip araç varlığı, bulut sağlayıcısı | İkili bayraklar + uyumluluk skoru |
| **Niyet Sinyalleri (Intent)** | Son 30 günde açılan ilgili iş ilanı sayısı, 10-K/blog anahtar kelime yoğunluğu, G2 kategori ziyareti | **Üstel zaman sönümlemesi (Recency Decay):** $\sum_i w_i e^{-\lambda \cdot \Delta t_i}$ |
| **Etkileşim / PLG (1P)** | Fiyatlandırma sayfası ziyareti, dokümantasyon oturum süresi, ürün içi aktif gün sayısı | 7 gün / 30 gün pencere oranı (velocity feature) |

---

## 3. Model Seçimi ve Olasılık Kalibrasyonu

Ham model çıktısı (örneğin XGBoost'un döndürdüğü skor) her zaman gerçek bir dönüşüm olasılığı değildir; sıralama (ranking) için iyidir ama **beklenen değer (Expected Value)** hesabı için kalibre edilmesi gerekir.

* **Aşama 1 (200 – 1.500 etiketli fırsat): L2 Düzenlileştirilmiş Lojistik Regresyon (`LogisticRegression`).** Yorumlanabilirliği yüksektir; katsayılar ($\beta_i$) doğrudan CRM ve satış liderliğine "hangi sinyalin dönüşüm ihtimalini kaç kat artırdığını" (odds ratio = $e^{\beta_i}$) açıklayabilir.
* **Aşama 2 (1.500+ etiketli fırsat): `XGBoost` / `LightGBM` + Isotonic veya Platt (Sigmoid) Kalibrasyonu.** Sinyaller arasındaki doğrusal olmayan etkileşimleri (örn. `Snowflake + Series B + Data Engineer ilanı` kombinasyonu) yakalar.

### 3.1. Python ile Kapalı Devre Eğitim, Kalibrasyon ve Ağırlık Güncelleme

```python
from __future__ import annotations
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, precision_recall_curve
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBClassifier

NUM_FEATURES = [
    "log_employees",
    "headcount_growth_6m",
    "intent_hiring_decayed_30d",
    "pricing_visits_14d",
    "docs_minutes_14d",
    "icp_tech_overlap_score",
]
CAT_FEATURES = ["industry_bucket", "cloud_provider", "funding_stage"]

def build_scoring_pipeline(model_type: str = "xgboost") -> Pipeline:
    preprocessor = ColumnTransformer(
        transformers=[
            ("num", Pipeline([
                ("impute", SimpleImputer(strategy="median")),
                ("scale", StandardScaler()),
            ]), NUM_FEATURES),
            ("cat", Pipeline([
                ("impute", SimpleImputer(strategy="constant", fill_value="UNKNOWN")),
                ("ohe", OneHotEncoder(handle_unknown="ignore")),
            ]), CAT_FEATURES),
        ]
    )

    if model_type == "logistic":
        base_clf = LogisticRegression(C=0.5, class_weight="balanced", max_iter=1000)
        return Pipeline([("prep", preprocessor), ("clf", base_clf)])

    # XGBoost + Platt (Sigmoid) Olasılık Kalibrasyonu
    xgb = XGBClassifier(
        n_estimators=250,
        max_depth=4,
        learning_rate=0.04,
        subsample=0.8,
        colsample_bytree=0.8,
        reg_lambda=2.0,
        eval_metric="logloss",
        random_state=42,
    )
    calibrated = CalibratedClassifierCV(estimator=xgb, method="sigmoid", cv=5)
    return Pipeline([("prep", preprocessor), ("clf", calibrated)])

def train_and_select_threshold(
    df: pd.DataFrame,
    target_col: str = "is_closed_won",
    min_precision: float = 0.25,
) -> dict:
    # Zamansal bölme (Time-based split): Asla rastgele karıştırma (random shuffle) yapma!
    df_sorted = df.sort_values("as_of_ts").reset_index(drop=True)
    split_idx = int(len(df_sorted) * 0.80)
    train_df, val_df = df_sorted.iloc[:split_idx], df_sorted.iloc[split_idx:]

    model = build_scoring_pipeline("xgboost")
    model.fit(train_df[NUM_FEATURES + CAT_FEATURES], train_df[target_col])

    val_probs = model.predict_proba(val_df[NUM_FEATURES + CAT_FEATURES])[:, 1]
    y_val = val_df[target_col].values

    pr_auc = average_precision_score(y_val, val_probs)
    brier = brier_score_loss(y_val, val_probs)

    # Hedef minimum precision'ı sağlayan en yüksek recall eşiğini seç
    precisions, recalls, thresholds = precision_recall_curve(y_val, val_probs)
    valid_idx = np.where(precisions[:-1] >= min_precision)[0]
    best_threshold = float(thresholds[valid_idx[0]]) if len(valid_idx) > 0 else 0.5

    return {
        "model": model,
        "pr_auc": round(float(pr_auc), 4),
        "brier_score": round(float(brier), 4),
        "tier1_threshold": round(best_threshold, 4),
    }
```

---

## 4. Precision-Recall Dengesi ve Ekonomik Eşik Seçimi

B2B dönüşüm verileri doğası gereği **dengesizdir (imbalanced)** — soğuk outbound'da `Closed-Won` oranı genellikle `%1 – %4` arasındadır. Bu nedenle **Accuracy** ve hatta **ROC-AUC** yanıltıcıdır; birincil değerlendirme metrikleri **PR-AUC (Average Precision)** ve kalibrasyon kalitesi için **Brier Score** olmalıdır.

Eşik (threshold) keyfi seçilmez; **Beklenen Değer (Expected Value)** formülüyle belirlenir:

$$\text{EV}(x) = P(\text{Won} \mid x) \cdot \text{ACV}(x) \cdot \text{GrossMargin} - C_{\text{enrich + research + outreach}}(x)$$

* $\text{EV}(x) > 0$ olan ve en yüksek sıralamadaki hesaplar **Tier 1** (Derin RAG + İnsan AE/SDR takibi) hattına girer.
* Maliyeti yalnızca düşük tutarlı otonom akışla karşılayanlar **Tier 2** hattına yönlendirilir.

---

## 5. Kavram Kayması İzleme (Concept & Data Drift Monitoring)

Bir model üretime alındıktan sonra dünya değişir: Rakip fiyat kırar, bir sinyal kaynağı API formatını değiştirir veya pazar daralır. İki tür kayma sürekli izlenir:

1. **Özellik Kayması (Data / Covariate Drift — PSI):** Üretimdeki girdi dağılımının eğitim dağılımından sapması **Population Stability Index (PSI)** ile haftalık ölçülür:

$$\text{PSI} = \sum_{b=1}^{B} \left(p_b^{\text{actual}} - p_b^{\text{expected}}\right) \cdot \ln\left(\frac{p_b^{\text{actual}}}{p_b^{\text{expected}}}\right)$$

* $\text{PSI} < 0.10$: Kararlı (aksiyon yok).
* $0.10 \le \text{PSI} < 0.25$: Orta sapma (uyarı + inceleme).
* $\text{PSI} \ge 0.25$: Kritik sapma (otomatik yeniden eğitim tetiklenir).

2. **Kavram Kayması (Concept Drift):** Tahmin edilen ortalama olasılık $\bar{P}(\text{Won})$ ile 60–90 gün sonra gerçekleşen `Closed-Won` oranı arasındaki fark (Calibration Error) `%20`'yi aşarsa, yeni CRM verileriyle model otomatik olarak yeniden eğitilir ve **Champion / Challenger (Gölge Dağıtım)** testine sokulur.

---

## 6. Mühendislik Kontrol Listesi

- [ ] **Point-in-Time Özellik Saklama:** Tüm eğitim özellikleri fırsat kapanış anından değil, ilk temas/fırsat açılış zaman damgasından (`as_of_ts`) çekiliyor (sıfır veri sızıntısı).
- [ ] **Zamansal Doğrulama (Time-Based Split):** Eğitim/doğrulama ayrımı rastgele değil kronolojik sırayla yapılıyor.
- [ ] **Olasılık Kalibrasyonu:** Model çıktıları `Platt` veya `Isotonic` yöntemle kalibre ediliyor; `Brier Score` izleniyor.
- [ ] **Dengesiz Veri Metrikleri:** Başarı `Accuracy` yerine `PR-AUC`, `Top-Decile Lift` ve beklenen gelir getirisi (EV) üzerinden ölçülüyor.
- [ ] **Otomatik Drift Alarmı:** Özellik PSI değerleri ve gerçekleşen dönüşüm kalibrasyonu haftalık kontrol edilip eşik aşıldığında yeniden eğitim boru hattı tetikleniyor.
- [ ] **Champion/Challenger Dağıtımı:** Yeni eğitilen model doğrudan eski modeli ezmiyor; en az 2 hafta gölge modda veya %20 trafikle karşılaştırıldıktan sonra devreye alınıyor.
