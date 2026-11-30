# Semantic matching — evaluation

Database: E:\Projects\coforce\data\coforce.db · as of 2026-11-25

## Part 1 — talent search (18 plain-English requests)

Relevant people per request: median 308. P@20 = share of the top 20 who are relevant.

| Method | Requests | P@20 | nDCG@20 | MRR |
|---|---|---|---|---|
| skill keywords (before) | skill names | 0.97 | 0.96 | 0.94 |
| skill keywords (before) | paraphrased | 0.05 | 0.04 | 0.06 |
| skill keywords (before) | all | 0.51 | 0.50 | 0.50 |
| TF-IDF | skill names | 0.54 | 0.53 | 0.59 |
| TF-IDF | paraphrased | 0.68 | 0.65 | 0.59 |
| TF-IDF | all | 0.61 | 0.59 | 0.59 |
| TF-IDF + keywords (hybrid) | skill names | 0.86 | 0.86 | 0.90 |
| TF-IDF + keywords (hybrid) | paraphrased | 0.68 | 0.66 | 0.64 |
| TF-IDF + keywords (hybrid) | all | 0.77 | 0.76 | 0.77 |
| transformer (all-MiniLM-L6-v2) | skill names | 0.50 | 0.51 | 0.78 |
| transformer (all-MiniLM-L6-v2) | paraphrased | 0.82 | 0.82 | 0.91 |
| transformer (all-MiniLM-L6-v2) | all | 0.66 | 0.67 | 0.84 |
| transformer + keywords (hybrid, all-MiniLM-L6-v2) | skill names | 0.98 | 0.99 | 1.00 |
| transformer + keywords (hybrid, all-MiniLM-L6-v2) | paraphrased | 0.83 | 0.83 | 0.91 |
| transformer + keywords (hybrid, all-MiniLM-L6-v2) | all | 0.91 | 0.91 | 0.95 |

Per request (P@20):

| Request | Kind | Relevant | skill keywords (before) | TF-IDF | TF-IDF + keywords (hybrid) | transformer (all-MiniLM-L6-v2) | transformer + keywords (hybrid, all-MiniLM-L6-v2) |
|---|---|---|---|---|---|---|---|
| Data engineer with PySpark, Databricks and Azure Data Factory | skill names | 339 | 1.00 | 0.65 | 1.00 | 0.35 | 1.00 |
| Selenium test automation engineer with Java and TestNG | skill names | 136 | 1.00 | 0.25 | 0.90 | 0.20 | 1.00 |
| Power BI developer with DAX and SQL | skill names | 158 | 1.00 | 0.50 | 0.95 | 0.35 | 1.00 |
| Spring Boot microservices developer with Kafka | skill names | 167 | 0.95 | 0.15 | 0.80 | 0.25 | 0.85 |
| React front-end developer with TypeScript | skill names | 107 | 0.85 | 0.00 | 0.05 | 0.25 | 1.00 |
| Kubernetes and Terraform DevOps engineer | skill names | 133 | 1.00 | 0.65 | 1.00 | 0.45 | 1.00 |
| Salesforce developer with Apex and Lightning Web Components | skill names | 336 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| SAP FICO consultant on S/4HANA | skill names | 273 | 1.00 | 0.70 | 1.00 | 0.65 | 1.00 |
| COBOL and JCL mainframe developer | skill names | 222 | 0.90 | 1.00 | 1.00 | 1.00 | 1.00 |
| someone who builds large-scale data processing jobs in Python on a lakehouse platform | paraphrased | 1040 | 0.45 | 0.95 | 1.00 | 0.90 | 1.00 |
| tester who automates browser-based regression suites | paraphrased | 577 | 0.00 | 0.45 | 0.45 | 0.30 | 0.30 |
| analyst who builds interactive management dashboards and reports | paraphrased | 492 | 0.00 | 0.95 | 0.95 | 1.00 | 1.00 |
| backend engineer building event-driven services on the JVM | paraphrased | 1097 | 0.00 | 0.00 | 0.00 | 0.85 | 0.85 |
| UI developer building single-page web applications | paraphrased | 407 | 0.00 | 0.30 | 0.30 | 1.00 | 1.00 |
| engineer who automates cloud infrastructure provisioning and container orchestration | paraphrased | 626 | 0.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| CRM platform developer for sales and service teams | paraphrased | 339 | 0.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| ERP finance and controlling functional consultant | paraphrased | 280 | 0.00 | 0.50 | 0.50 | 0.50 | 0.50 |
| engineer building assistants that answer questions over company documents with large language models | paraphrased | 177 | 0.00 | 0.95 | 0.95 | 0.85 | 0.85 |

## Part 2 — effect on matching (transformer, ±6 points)

Open demands compared: 96

| Measure | Value |
|---|---|
| Top 10 unchanged (share of people kept) | 86% |
| Average move of the previous top 25 (places) | 3.2 |
| Top 10 who already worked on this project type — before | 61% |
| … after | 62% |
| Fit labels changed (all candidates, all demands) | 0 |

_Synthetic data and our own relevance rule: read these as a comparison between methods, not real-world accuracy._