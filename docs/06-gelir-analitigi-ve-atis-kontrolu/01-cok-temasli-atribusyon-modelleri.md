# 6.1. Çok Temaslı Atribüsyon Modelleri (Multi-Touch Attribution & Markov Zincirleri)

> *"Bir kurumsal B2B sözleşmesi, ortalama 6 ila 10 karar vericinin 4 ila 9 ay boyunca gerçekleştirdiği 25'ten fazla temas noktasının bileşkesidir. Tüm geliri son tıklanan 'Demo İste' butonuna yazmak, futbol maçındaki tek golün tüm kredisini topa son dokunan forvete verip orta sahayı ve kaleciyi işten çıkarmaya benzer."*

---

## 1. B2B Atribüsyonunun Matematiksel Problemi

B2C e-ticaretin aksine B2B gelir döngülerinde atribüsyon (kredi dağıtımı) üç yapısal zorluk barındırır:

1. **Çoklu Karar Verici (Buying Committee):** İlk teknik blog yazısını bir Senior Engineer okur, soğuk e-postaya VP Engineering yanıt verir, fiyatlandırma sayfasını CFO inceler ve sözleşmeyi CTO imzalar. Temaslar **kişi (contact)** değil, **hesap (account)** düzeyinde birleştirilmelidir.
2. **Uzun Gecikme ve Gürültü:** İlk temas ile `Closed-Won` arasında 120+ gün olabilir.
3. **Karanlık Sosyal (Dark Social):** Podcast dinlemeleri, özel Slack/Discord topluluklarındaki tavsiyeler ve arkadaş yönlendirmeleri UTM parametresi bırakmaz.

---

## 2. Kural Tabanlı (Heuristic) Modeller vs. Veri Odaklı Modeller

| Model | Kredi Dağıtım Kuralı | Güçlü Yönü | Yapısal Kör Noktası |
| :--- | :--- | :--- | :--- |
| **First-Touch** | %100 ilk temas noktasına | Talep yaratan üst huni kanallarını gösterir | Kapanışı sağlayan orta/alt huni çabalarını sıfırlar |
| **Last-Touch** | %100 dönüşüm öncesi son temasa | Uygulaması basit, talep yakalama kanallarını ölçer | Markayı ve ihtiyacı yaratan ilk sinyalleri yok sayar |
| **Linear (Doğrusal)** | Her temasa eşit $1/N$ kredi | Tüm kanalları görünür kılar | Düşük etkili bir e-posta açılması ile kritik demo görüşmesine eşit ağırlık verir |
| **Time-Decay** | Dönüşüme yaklaştıkça üstel artan kredi: $w_i \propto 2^{-\Delta t_i / H}$ ($H$: yarı ömür, örn. 14 gün) | Uzun satış döngülerinde güncel katalizörleri öne çıkarır | İlk farkındalık kanalını sistematik olarak küçümser |
| **U-Shaped (Position-Based)** | %40 İlk Temas, %40 Fırsat Yaratan (Lead Creation), %20 ara temaslar | Talep yaratma ve yakalamayı dengeler | Ağırlıklar (%40/%40/%20) keyfidir; veriden öğrenilmez |
| **Markov Zincirleri (Data-Driven)** | Geçiş olasılıkları ve **Çıkarma Etkisi (Removal Effect)** | Her kanalın dönüşüm olasılığına *gerçek marjinal katkısını* veriden hesaplar | Anlamlı sonuç için yeterli dönüşüm hacmi (en az 150–300 yolculuk) gerekir |

---

## 3. Markov Zincirleri ve Çıkarma Etkisi (Removal Effect)

Bir hesabın temas yolculuğunu durumlar arası geçiş yapan bir **Markov Zinciri** olarak modelleriz:
* Başlangıç durumu: `START`
* Ara durumlar: Kanal/sinyal düğümleri (`OUTBOUND_EMAIL`, `TECH_BLOG`, `LINKEDIN_DM`, `WEBINAR`, `PLG_SIGNUP`, `DARK_SOCIAL`)
* Yutucu (Absorbing) son durumlar: `CONVERSION` (`Closed-Won`) ve `NULL` (`Closed-Lost` veya zaman aşımı).

```text
             0.45                     0.35
[START] ──────────► [TECH_BLOG] ──────────────► [PLG_SIGNUP] ──0.60──► [CONVERSION]
   │                     │                            │
   │ 0.55                │ 0.25                       │ 0.40
   ▼                     ▼                            ▼
[OUTBOUND_EMAIL] ──► [LINKEDIN_DM] ──0.20──► [CONVERSION]
                         │
                         └──0.80──► [NULL]
```

**Çıkarma Etkisi (Removal Effect) Formülü:**
Tüm kanallar varken sistemin `START → CONVERSION` toplam dönüşüm olasılığı $P(\text{Conv})$ olsun. Bir $c$ kanalını grafikten tamamen çıkardığımızda (ona gelen tüm geçişleri `NULL` durumuna yönlendirdiğimizde) kalan dönüşüm olasılığı $P(\text{Conv} \mid \neg c)$ olur. $c$ kanalının çıkarma etkisi:

$$R(c) = 1 - \frac{P(\text{Conv} \mid \neg c)}{P(\text{Conv})}$$

Her kanalın normalize edilmiş gelir atribüsyon payı:

$$W(c) = \frac{R(c)}{\sum_{k \in C} R(k)}, \qquad \text{AttributedRevenue}(c) = W(c) \cdot \text{TotalRevenue}$$

---

## 4. SQL ile Hesap Düzeyi Yolculuk İnşası (Buying Committee Aggregation)

Markov modelini beslemeden önce, aynı hesaptaki farklı paydaşların temasları zaman sırasıyla birleştirilir ve ardışık tekrar eden gürültülü temaslar (örn. aynı gün 3 kez blog ziyareti) tekilleştirilir:

```sql
WITH account_touches AS (
    SELECT
        t.account_id,
        o.opportunity_id,
        o.stage_name,
        COALESCE(o.arr_amount, 0) AS arr_amount,
        t.channel,
        t.occurred_at,
        LAG(t.channel) OVER (
            PARTITION BY t.account_id, o.opportunity_id
            ORDER BY t.occurred_at
        ) AS prev_channel
    FROM gtm_touchpoints t
    LEFT JOIN crm_opportunities o
        ON o.account_id = t.account_id
       AND t.occurred_at BETWEEN (o.created_at - INTERVAL '180 days') AND COALESCE(o.closed_at, NOW())
    WHERE t.occurred_at >= NOW() - INTERVAL '365 days'
),
deduped_paths AS (
    SELECT
        account_id,
        opportunity_id,
        MAX(CASE WHEN stage_name = 'Closed-Won' THEN 1 ELSE 0 END) AS is_converted,
        MAX(CASE WHEN stage_name = 'Closed-Won' THEN arr_amount ELSE 0 END) AS revenue,
        ARRAY_AGG(channel ORDER BY occurred_at) AS channel_path
    FROM account_touches
    WHERE channel IS DISTINCT FROM prev_channel   -- Ardışık aynı kanal tekrarını sıkıştır
    GROUP BY account_id, opportunity_id
)
SELECT account_id, opportunity_id, is_converted, revenue, channel_path
FROM deduped_paths
WHERE CARDINALITY(channel_path) >= 1;
```

---

## 5. Python ile Markov Zinciri Atribüsyon Motoru

Yutucu Markov zincirinin temel matrisini ($N = (I - Q)^{-1}$) kullanarak geçiş olasılıklarını simülasyon hatası olmadan **analitik (kapalı form)** olarak çözüyoruz:

```python
from __future__ import annotations
from collections import Counter
import numpy as np

def compute_markov_attribution(
    paths: list[tuple[list[str], bool]],
    total_revenue: float,
) -> dict[str, dict[str, float]]:
    """
    paths: [(["OUTBOUND_EMAIL", "TECH_BLOG", "PLG_SIGNUP"], True), ...]
    Analitik absorbing Markov zinciri ile Removal Effect ve gelir paylarını hesaplar.
    """
    channels = sorted({ch for path, _ in paths for ch in path})
    transient_states = ["START"] + channels
    idx = {state: i for i, state in enumerate(transient_states)}
    n_t = len(transient_states)

    # Geçiş sayacı: Q (transient -> transient), R (transient -> [CONVERSION, NULL])
    trans_counts = Counter()
    row_totals = Counter()

    for path, converted in paths:
        full_seq = ["START"] + path + (["CONVERSION"] if converted else ["NULL"])
        for a, b in zip(full_seq, full_seq[1:]):
            trans_counts[(a, b)] += 1
            row_totals[a] += 1

    Q = np.zeros((n_t, n_t), dtype=float)
    R = np.zeros((n_t, 2), dtype=float)  # col 0 = CONVERSION, col 1 = NULL

    for (a, b), cnt in trans_counts.items():
        if a not in idx:
            continue
        p = cnt / row_totals[a]
        if b in idx:
            Q[idx[a], idx[b]] = p
        elif b == "CONVERSION":
            R[idx[a], 0] = p
        elif b == "NULL":
            R[idx[a], 1] = p

    def conversion_prob(Q_mat: np.ndarray, R_mat: np.ndarray) -> float:
        # Temel matris N = (I - Q)^(-1); B = N @ R -> B[0, 0] = P(START -> CONVERSION)
        I = np.eye(Q_mat.shape[0])
        N = np.linalg.pinv(I - Q_mat)
        B = N @ R_mat
        return float(B[0, 0])

    base_conv_prob = conversion_prob(Q, R)
    if base_conv_prob <= 0.0:
        return {}

    removal_effects: dict[str, float] = {}
    for ch in channels:
        c_i = idx[ch]
        Q_mod = Q.copy()
        R_mod = R.copy()
        # Kanalı kaldır: ch durumuna giren tüm akışı doğrudan NULL'a yönlendir
        incoming = Q_mod[:, c_i].copy()
        Q_mod[:, c_i] = 0.0
        R_mod[:, 1] += incoming
        Q_mod[c_i, :] = 0.0
        R_mod[c_i, :] = [0.0, 1.0]

        conv_without = conversion_prob(Q_mod, R_mod)
        removal_effects[ch] = max(0.0, 1.0 - (conv_without / base_conv_prob))

    total_re = sum(removal_effects.values()) or 1.0
    results: dict[str, dict[str, float]] = {}
    for ch, re_val in removal_effects.items():
        weight = re_val / total_re
        results[ch] = {
            "removal_effect": round(re_val, 4),
            "attribution_share": round(weight, 4),
            "attributed_revenue": round(weight * total_revenue, 2),
        }
    return results
```

---

## 6. Karanlık Sosyal (Dark Social) ve Öz-Bildirim Entegrasyonu

Dijital izleme (UTM, çerez, webhook) kurumsal satın alma kararlarının yalnızca ~%50–65'ini görebilir. Geri kalanını yakalamak için **Hibrit Atribüsyon** uygulanır:

1. **Self-Reported Attribution (SRA):** Demo/kayıt formuna zorunlu olmayan, açık uçlu tek bir metin alanı eklenir: *"Bizi ilk nereden duydunuz?"*
2. **LLM Normalizasyonu:** Kullanıcının yazdığı *"Mühendislik ekibimizdeki bir arkadaş Slack'te paylaştı"* veya *"Geçen hafta CTO podcast'inde dinledim"* yanıtları bir LLM sınıflandırıcı ile standart kanal etiketlerine (`DARK_SOCIAL_PEER`, `PODCAST`, `COMMUNITY_SLACK`) dönüştürülür.
3. **Yolculuk Enjeksiyonu:** Eğer dijital iz ilk temas olarak `DIRECT` veya `BRANDED_SEARCH` gösteriyorsa, SRA'dan gelen `DARK_SOCIAL_*` etiketi yolculuğun en başına (`t = t_first - 1 day`) enjekte edilerek Markov modelinin "Direct" kanalına haksız kredi yazması engellenir.

---

## 7. Mühendislik Kontrol Listesi

- [ ] **Hesap Düzeyi Birleştirme:** Temas noktaları tekil lead yerine `account_id` + `opportunity_id` bağlamında tüm satın alma komitesini kapsayacak şekilde birleştiriliyor.
- [ ] **Lookback Penceresi:** Ortalama satış döngüsünün 1.5x–2x'i kadar (örn. 180 gün) tutarlı bir geriye dönük pencere tanımlandı.
- [ ] **Yeterli Örneklem Kontrolü:** Dönüşüm sayısı `< 150` olan erken aşama segmentlerde Markov yerine Time-Decay + U-Shaped karşılaştırmalı raporlanıyor.
- [ ] **Dark Social Birleştirmesi:** Formlardaki açık uçlu öz-bildirimler LLM ile normalize edilip `DIRECT` / `BRANDED_SEARCH` öncesine işleniyor.
- [ ] **Üçgenleme (Triangulation):** Atribüsyon çıktıları, periyodik coğrafi/segment bazlı **artımsallık testleri (holdout / incrementality tests)** ile doğrulanıyor; korelasyon tek başına nedensellik kabul edilmiyor.
