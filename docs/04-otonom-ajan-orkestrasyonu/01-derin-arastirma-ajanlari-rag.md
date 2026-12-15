# 4.1. Derin Araştırma Ajanları ve B2B Hesap İstihbaratı İçin RAG Mimarisi

> *"Yapay zeka modelleri kendi başlarına birer ansiklopedi değil, muhakeme (reasoning) motorlarıdır. Onlara güncel, doğrulanmış ve kaynak gösterimli bağlam (context) sağlamadığınız sürece ürettikleri metinler yalnızca istatistiksel olarak ikna edici halüsinasyonlardır."*

---

## 1. İlk Prensiplerden Problem Tanımı

Geleneksel B2B satış süreçlerinde bir SDR'ın (Sales Development Representative) hedef kurumu araştırması — şirketin son 10-K/faaliyet raporunu okuması, mühendislik bloglarını taraması, açık iş ilanlarındaki teknoloji yığınını incelemesi ve son basın bültenlerini sentezlemesi — hesap başına ortalama **25–45 dakika** sürer. Bu maliyet nedeniyle ekipler ya araştırmadan vazgeçip genel şablonlara döner ya da yalnızca en üst %5'lik kurumsal (Enterprise) segmenti derinlemesine inceleyebilir.

**Derin Araştırma Ajanları (Deep Research Agents)** ve **Retrieval-Augmented Generation (RAG)** mimarisi, bu doğrusal insan darboğazını kırarak her hedef hesap için saniyeler içinde ve birkaç sent maliyetle doğrulanabilir, kaynak gösterimli (citation-grounded) bir **Hesap İstihbarat Dosyası (Account Dossier)** üretir.

Bu belgede, tek bir alan adı (`acme.io`) tetiklendiğinde çok kaynaklı veriyi toplayan, hibrit indeksleyen, **LangGraph** durum grafiğiyle çok adımlı araştırma yürüten ve sıkı token/maliyet bütçesi altında çalışan üretim sınıfı (production-grade) bir RAG ajan mimarisi tasarlayacağız.

---

## 2. B2B Hesap İstihbaratı Veri Kaynakları ve Yapısı

Kurumsal satın alma sinyalleri tek bir belgede bulunmaz; yapılandırılmış ve yapılandırılmamış heterojen kaynaklara dağılmıştır:

| Veri Kaynağı | Çıkarılan İstihbarat Sinyalleri | Yenileme Sıklığı (TTL) | Öncelikli Parçalama (Chunking) Stratejisi |
| :--- | :--- | :--- | :--- |
| **10-K / Faaliyet Raporları (SEC EDGAR / KAP)** | Stratejik öncelikler, risk faktörleri (Item 1A), CAPEX/AR-GE bütçesi, yeni pazar açılımları | 90 gün (Çeyreklik) | Hiyerarşik Bölüm Bazlı (Section-Aware Markdown/HTML) |
| **Teknik Bloglar & Mühendislik Yayınları** | Kullanılan altyapı, ölçekleme darboğazları, migrasyon projeleri (örn. "Postgres'ten ClickHouse'a geçiş") | 14 gün | Semantik + Kod Bloğu Koruyucu Parçalama |
| **Kariyer Sayfaları & İş İlanları** | Yeni kurulan ekipler, aranan araçlar (`Snowflake`, `Kafka`, `SOC2`), acil teknik borçlar | 7 gün | İlan Bazlı Atomik Doküman (Metadata zenginleştirmeli) |
| **Haberler, Basın Bültenleri & Podcastler** | Yatırım turları, C-level atamalar, M&A süreçleri, ürün lansmanları | 3 gün | Tarih Damgalı Kayan Pencere (Sliding Window) |
| **Ürün Dokümantasyonu & Changelog** | API olgunluğu, kurumsal güvenlik özellikleri (SSO, SAML), yeni entegrasyonlar | 14 gün | Başlık Ağacı (Header Tree) Parçalama |

---

## 3. Uçtan Uca Sistem Topolojisi

```text
[Tetikleyici: domain="acme.io", trigger_signal="HIRING_DATA_ENG"]
                             │
                             ▼
              ┌──────────────────────────────┐
              │   1. TOPLAMA & ÖN İŞLEME     │
              │  • SEC/KAP Parser            │
              │  • Tech Blog & News Crawler  │
              │  • Job Board Normalizer      │
              └──────────────┬───────────────┘
                             │ (Ham Markdown + Metadata)
                             ▼
              ┌──────────────────────────────┐
              │  2. PARÇALAMA & İNDEKSLEME   │
              │  • Parent-Child Chunking     │
              │  • Sparse Index (BM25/SPLADE)│
              │  • Dense Index (pgvector)    │
              └──────────────┬───────────────┘
                             │
                             ▼
              ┌──────────────────────────────┐
              │ 3. LANGGRAPH ARAŞTIRMA DÖNGÜ │
              │  Planner ─► Hybrid Retriever │
              │     ▲            │           │
              │     │       Reranker (Cross) │
              │     │            ▼           │
              │  Critic ◄── Synthesizer      │
              │ (Yeterlilik & Citation Check)│
              └──────────────┬───────────────┘
                             │ (Pydantic AccountDossier JSON)
                             ▼
              [Feature Store / Mesaj Sentezleyici]
```

---

## 4. Parçalama (Chunking) ve Hibrit Erişim (Hybrid Retrieval)

### 4.1. Neden Yalnızca Vektör (Dense) Arama Yetersizdir?

B2B istihbaratında sorgular genellikle **kesin anahtar kelimeler** (ürün kodları, regülasyon adları: `SOC2 Type II`, `HIPAA`, `Kubernetes`, `Item 1A`) ile **kavramsal niyetlerin** ("veri altyapısı maliyetlerini düşürme girişimi") birleşimidir.

* **Dense Embeddings (Yoğun Vektörler):** Semantik benzerliği yakalar ("maliyet optimizasyonu" ↔ "FinOps girişimi"), ancak nadir geçen özel isimlerde, sürüm numaralarında ve kısaltmalarda körleşebilir.
* **BM25 (Seyrek / Leksikal Arama):** Kesin terim eşleşmelerinde (TF-IDF tabanlı) çok güçlüdür, ancak eşanlamlıları kaçırır.

Çözüm, iki skoru **Reciprocal Rank Fusion (RRF)** ile birleştiren **Hibrit Erişim** ve ardından bir **Cross-Encoder Reranker** ile ilk $k$ adayı yeniden sıralamaktır:

$$\text{RRF}(d) = \sum_{r \in \{\text{BM25}, \text{Dense}\}} \frac{1}{k + \text{rank}_r(d)}, \quad k = 60$$

### 4.2. PostgreSQL (`pgvector` + `tsvector`) ile Hibrit Erişim Şeması

Ayrı bir vektör veritabanı yönetmek yerine, GTM veri ambarının kalbi olan PostgreSQL üzerinde hem `pgvector` hem de tam metin arama (`GIN` indeksi) kullanarak operasyonel karmaşıklığı minimize edebiliriz:

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE account_knowledge_chunks (
    chunk_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    account_domain  TEXT NOT NULL,
    source_type     TEXT NOT NULL,          -- '10K', 'TECH_BLOG', 'JOB_POST', 'NEWS'
    source_url      TEXT NOT NULL,
    published_at    TIMESTAMPTZ,
    parent_doc_id   UUID NOT NULL,
    section_path    TEXT,                   -- örn. 'Item 1A > Infrastructure Risks'
    content         TEXT NOT NULL,
    content_tsv     TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
    embedding       VECTOR(1536) NOT NULL,
    token_count     INT NOT NULL,
    ingested_at     TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_chunks_domain ON account_knowledge_chunks (account_domain);
CREATE INDEX idx_chunks_tsv ON account_knowledge_chunks USING GIN (content_tsv);
CREATE INDEX idx_chunks_vec ON account_knowledge_chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- RRF tabanlı Hibrit Arama Sorgusu
WITH dense_hits AS (
    SELECT chunk_id,
           ROW_NUMBER() OVER (ORDER BY embedding <=> $1::vector) AS r_dense
    FROM account_knowledge_chunks
    WHERE account_domain = $2
    LIMIT 40
),
sparse_hits AS (
    SELECT chunk_id,
           ROW_NUMBER() OVER (ORDER BY ts_rank_cd(content_tsv, plainto_tsquery('english', $3)) DESC) AS r_sparse
    FROM account_knowledge_chunks
    WHERE account_domain = $2
      AND content_tsv @@ plainto_tsquery('english', $3)
    LIMIT 40
),
fused AS (
    SELECT COALESCE(d.chunk_id, s.chunk_id) AS chunk_id,
           COALESCE(1.0 / (60 + d.r_dense), 0.0) +
           COALESCE(1.0 / (60 + s.r_sparse), 0.0) AS rrf_score
    FROM dense_hits d
    FULL OUTER JOIN sparse_hits s ON d.chunk_id = s.chunk_id
)
SELECT c.chunk_id, c.source_type, c.source_url, c.published_at, c.content, f.rrf_score
FROM fused f
JOIN account_knowledge_chunks c ON c.chunk_id = f.chunk_id
ORDER BY f.rrf_score DESC
LIMIT 12;
```

### 4.3. Parent-Child (Küçükten Büyüğe) Parçalama

Küçük parçalar (256–384 token) arama hassasiyetini (retrieval precision) artırır; ancak LLM'e yalnızca küçük parçayı vermek bağlamı koparır. **Parent-Child** mimarisinde:
1. İndeksleme ve arama **child chunk** (300 token, %15 örtüşme) üzerinden yapılır.
2. LLM bağlam penceresine ilgili child chunk'ın bağlı olduğu **parent section** (900–1200 token) enjekte edilir.

---

## 5. LangGraph Durum Grafiği Tasarımı

Tek seferlik (single-shot) RAG, karmaşık B2B araştırmalarında yetersiz kalır. Örneğin bir 10-K raporunda "yeni veri platformu yatırımı" ibaresi geçtiğinde, ajanın bu ipucunu takip edip şirketin mühendislik blogunda hangi teknolojiyi seçtiğini ikinci bir alt sorguyla (sub-query) araştırması gerekir.

Bunun için döngüsel, durum koruyan (stateful) ve üst sınırla (max iterations & token budget) kısıtlanmış bir **LangGraph** grafiği tasarlarız:

```python
from __future__ import annotations
from typing import Annotated, Literal, TypedDict
import operator
from pydantic import BaseModel, Field, HttpUrl
from langgraph.graph import StateGraph, END

class CitedFact(BaseModel):
    claim: str = Field(description="Doğrulanmış, somut iş veya teknik bulgu.")
    evidence_quote: str = Field(description="Kaynak metinden birebir alıntı (<= 30 kelime).")
    source_url: HttpUrl
    source_type: Literal["10K", "TECH_BLOG", "JOB_POST", "NEWS"]
    confidence: float = Field(ge=0.0, le=1.0)

class AccountDossier(BaseModel):
    account_domain: str
    executive_summary: str
    pain_points: list[CitedFact]
    tech_stack_signals: list[CitedFact]
    strategic_initiatives: list[CitedFact]

class ResearchState(TypedDict):
    account_domain: str
    trigger_signal: str
    pending_queries: list[str]
    executed_queries: Annotated[list[str], operator.add]
    retrieved_chunks: Annotated[list[dict], operator.add]
    dossier: AccountDossier | None
    coverage_score: float
    iteration: int
    tokens_used: int
    max_tokens: int
    max_iterations: int

def plan_queries(state: ResearchState) -> dict:
    """Tetikleyici sinyale ve eksik bilgi alanlarına göre hedefli arama sorguları üretir."""
    if state["iteration"] == 0:
        queries = [
            f"{state['account_domain']} {state['trigger_signal']} architecture bottlenecks",
            f"{state['account_domain']} strategic priorities annual report 10-K risk factors",
            f"{state['account_domain']} engineering blog migration scale infrastructure",
        ]
    else:
        # Critic düğümünün belirlediği boşluklara yönelik takip sorgusu üretilir
        queries = [f"{state['account_domain']} cost optimization compliance roadmap"]
    return {"pending_queries": queries, "iteration": state["iteration"] + 1}

def retrieve_and_rerank(state: ResearchState) -> dict:
    """Hibrit (BM25 + Dense) arama yapar, deduplicate eder ve Cross-Encoder ile sıralar."""
    new_chunks: list[dict] = []
    for q in state["pending_queries"]:
        # Üretimde burada async pgvector + BM25 + reranker çağrılır
        hits = hybrid_search_with_rerank(state["account_domain"], q, top_k=5)
        new_chunks.extend(hits)
    return {
        "retrieved_chunks": deduplicate_by_chunk_id(new_chunks),
        "executed_queries": state["pending_queries"],
        "pending_queries": [],
    }

def synthesize_dossier(state: ResearchState) -> dict:
    """Yalnızca retrieved_chunks içindeki kanıtlarla Pydantic AccountDossier üretir."""
    dossier, used_tokens = llm_structured_synthesize(
        domain=state["account_domain"],
        chunks=state["retrieved_chunks"],
        schema=AccountDossier,
    )
    return {
        "dossier": dossier,
        "tokens_used": state["tokens_used"] + used_tokens,
    }

def evaluate_grounding_and_coverage(state: ResearchState) -> dict:
    """
    Deterministik citation doğrulaması:
    1. Her CitedFact.source_url mutlaka retrieved_chunks içinde bulunmalıdır.
    2. Her evidence_quote kaynak metnin alt dizesi (normalized substring) olmalıdır.
    """
    valid_urls = {c["source_url"] for c in state["retrieved_chunks"]}
    valid_corpus = "\n".join(c["content"].lower() for c in state["retrieved_chunks"])
    dossier = state["dossier"]

    verified_count = 0
    total_count = 0
    if dossier:
        for fact in dossier.pain_points + dossier.tech_stack_signals + dossier.strategic_initiatives:
            total_count += 1
            quote_ok = fact.evidence_quote.lower().strip() in valid_corpus
            url_ok = str(fact.source_url) in valid_urls
            if quote_ok and url_ok:
                verified_count += 1

    coverage = (verified_count / max(total_count, 1)) if total_count >= 3 else 0.0
    return {"coverage_score": coverage}

def should_continue(state: ResearchState) -> Literal["planner", "end"]:
    if state["coverage_score"] >= 0.85:
        return "end"
    if state["iteration"] >= state["max_iterations"]:
        return "end"
    if state["tokens_used"] >= state["max_tokens"]:
        return "end"
    return "planner"

builder = StateGraph(ResearchState)
builder.add_node("planner", plan_queries)
builder.add_node("retriever", retrieve_and_rerank)
builder.add_node("synthesizer", synthesize_dossier)
builder.add_node("critic", evaluate_grounding_and_coverage)

builder.set_entry_point("planner")
builder.add_edge("planner", "retriever")
builder.add_edge("retriever", "synthesizer")
builder.add_edge("synthesizer", "critic")
builder.add_conditional_edges("critic", should_continue, {"planner": "planner", "end": END})

research_graph = builder.compile()
```

---

## 6. Kaynak Gösterimi ve Halüsinasyon Önleme (Citation Grounding)

Üretim ortamında "kaynak göstermesini prompt ile istemek" tek başına güvenli değildir. Modeller var olmayan URL'ler uydurabilir veya gerçek bir URL'ye alakasız bir iddia atfedebilir. Üç katmanlı doğrulama uygulanır:

1. **Kapalı Bağlam Enjeksiyonu (Closed-Book Context):** Modele her parça `[CHUNK_ID: 14 | URL: https://...]` etiketiyle verilir ve yalnızca bu kimliklere atıf yapması zorunlu tutulur.
2. **Deterministik Alt Dize Kontrolü:** `evidence_quote` alanının, atıf yapılan `chunk_id` içeriğinde normalize edilmiş metin olarak gerçekten yer aldığı Python koduyla doğrulanır. Eşleşmeyen bulgular sessizce düşürülür (drop) veya tekrar senteze gönderilir.
3. **Zamansal Geçerlilik (Recency Decay):** 24 aydan eski bir haber veya iş ilanı, güncel bir satın alma sinyali olarak kullanılamaz. Retrieval skoruna üstel zaman sönümlemesi uygulanır:

$$\text{Score}_{\text{final}}(d) = \text{Score}_{\text{rerank}}(d) \cdot \exp\left(-\lambda \cdot \text{age\_days}(d)\right)$$

---

## 7. Maliyet ve Token Bütçeleme (Cost & Token Budgeting)

Binlerce hesabı her hafta otonom olarak araştıran bir GTM motorunda kontrolsüz döngüler faturayı katlayabilir. Model yönlendirmesi (Model Routing) ve sıkı bütçe sınırları şarttır:

| Aşama | Görev | Önerilen Model Sınıfı | Ortalama Token (Giriş / Çıkış) | Tahmini Birim Maliyet |
| :--- | :--- | :--- | :--- | :--- |
| **1. Embedding** | Parça vektörleme | `text-embedding-3-small` | ~15.000 / 0 | \$0.0003 |
| **2. Sorgu Planlama** | Alt sorgu üretimi | Küçük / Hızlı Model (Haiku / GPT-4o-mini) | 800 / 200 | \$0.0002 |
| **3. Reranking** | İlk 24 → 8 parça seçimi | Cross-Encoder (Cohere Rerank / BGE) | ~12.000 | \$0.0010 |
| **4. Sentez** | `AccountDossier` çıkarımı | Güçlü Muhakeme Modeli (Sonnet / GPT-4o) | 6.500 / 900 | \$0.0240 |
| **5. Önbellek (Cache)** | Aynı hesapta 7 gün içi tekrar | Redis / Postgres Dossier Cache | 0 / 0 | \$0.0000 |
| **Toplam (Cache Miss)** | Tek hesap derin araştırma | **Hibrit Yönlendirme** | **~22.300 giriş / 1.100 çıkış** | **~\$0.025 – \$0.035** |

**Maliyet Koruma Kuralları:**
* **Hard Token Cap:** Her grafik çalıştırması `max_tokens = 25_000` ve `max_iterations = 2` ile sınırlandırılır.
* **Tiered Research:** Yalnızca ICP skoru $\ge 70$ olan hesaplar derin araştırma (10-K + tam RAG) hattına girer; orta segment hesaplar yalnızca hafif sinyal özetlemesi (~\$0.003) kullanır.
* **Prompt Caching:** Sistem talimatları ve şirketimizin ürün/değer önerisi kataloğu sabit önek (static prefix) olarak yerleştirilip sağlayıcı prompt önbelleğinden (%50–90 giriş indirimi) yararlanılır.

---

## 8. Mühendislik Kontrol Listesi

- [ ] **Veri Kaynağı TTL Yönetimi:** Her kaynak tipi (`10K`, `JOB_POST`, `NEWS`) için ayrı son kullanma süresi tanımlandı ve bayat veriler otomatik yeniden indeksleniyor.
- [ ] **Hibrit Arama + Reranking:** Yalnızca kosinüs benzerliği değil; BM25 + Dense RRF füzyonu ve Cross-Encoder yeniden sıralama aktif.
- [ ] **Parent-Child Parçalama:** Arama küçük parçalarda yapılıyor, LLM'e genişletilmiş üst bağlam veriliyor.
- [ ] **Deterministik Citation Kontrolü:** Üretilen her `CitedFact` nesnesinin `source_url` ve `evidence_quote` alanları kod seviyesinde doğrulanıyor.
- [ ] **Döngü ve Bütçe Emniyeti:** LangGraph grafiğinde `max_iterations` ve `max_tokens` devre kesicileri (circuit breakers) zorunlu.
- [ ] **Hesap Düzeyi Önbellekleme:** Aynı alan adı için birden fazla karar vericiye ulaşılırken `AccountDossier` yeniden üretilmiyor, önbellekten paylaşılıyor.
- [ ] **Gözlemlenebilirlik (Observability):** Her araştırma çalıştırmasının gecikmesi (p50/p95), token tüketimi ve doğrulanan alıntı oranı izleme sistemine (OpenTelemetry / Langfuse) kaydediliyor.
