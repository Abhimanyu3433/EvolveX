# Coforce synthetic data — sanity report (as of 2026-11-25)

## Table sizes
| table | rows |
|---|---|
| accounts | 111 |
| allocations | 26264 |
| certifications | 3822 |
| courses | 549 |
| demand_skills | 5877 |
| demands | 790 |
| employee_skills | 132439 |
| employees | 10000 |
| ibus | 9 |
| project_skills | 21603 |
| projects | 671 |
| role_family_skills | 321 |
| skill_relations | 182 |
| skill_synonyms | 237 |
| skills | 251 |
| training_batches | 869 |
| training_enrollments | 16683 |
| users | 10000 |

## Workforce by status
| status | employees |
|---|---|
| allocated | 8434 |
| bench | 1112 |
| corporate | 250 |
| notice | 146 |
| training | 58 |

Bench share (delivery, incl. training): **12.0%**

## Employees by IBU
| ibu_id | employees | bench |
|---|---|---|
| AGR | 595 | 82 |
| BFS | 1977 | 257 |
| ENU | 708 | 95 |
| HLS | 1297 | 135 |
| INS | 1308 | 151 |
| MFG | 927 | 130 |
| RCG | 1156 | 106 |
| TMT | 842 | 80 |
| TTA | 1190 | 134 |

## Grade pyramid
| grade | employees |
|---|---|
| A1 | 953 |
| A2 | 2794 |
| A3 | 2492 |
| B1 | 1590 |
| B2 | 982 |
| C1 | 578 |
| C2 | 358 |
| D1 | 140 |
| D2 | 113 |

## Role families (delivery)
| role_family | employees |
|---|---|
| Java Full Stack | 1266 |
| Data Engineering | 1190 |
| Quality Engineering | 1059 |
| Cloud & DevOps | 708 |
| .NET Development | 701 |
| BI & Analytics | 538 |
| SAP | 505 |
| Data Science & ML | 498 |
| Application Support | 488 |
| Frontend Engineering | 462 |
| Project & Delivery Management | 370 |
| Salesforce | 362 |
| Mobile Engineering | 337 |
| Business Analysis | 278 |
| Mainframe | 232 |
| Cybersecurity | 220 |
| Generative AI Engineering | 192 |
| Insurance Platforms | 175 |
| ServiceNow & ITSM | 169 |

## Bench aging (days)
| stat | aging_days |
|---|---|
| count | 1170.0 |
| mean | 35.8 |
| std | 36.5 |
| min | 0.0 |
| 25% | 8.0 |
| 50% | 26.0 |
| 75% | 55.0 |
| max | 192.0 |

## Current account residency (allocated employees)
| residency | employees |
|---|---|
| <12m | 5661 |
| 12-18m | 1419 |
| 18-24m | 804 |
| 24-36m | 554 |
| 36-60m | 164 |
| 60m+ | 17 |

Past 24-month rotation threshold: **735** employees

Rolling off in the next 60 days: **1016** employees

## Skills per employee
| stat | skills |
|---|---|
| count | 10000.0 |
| mean | 13.2 |
| std | 4.6 |
| min | 2.0 |
| 25% | 10.0 |
| 50% | 13.0 |
| 75% | 16.0 |
| max | 36.0 |

## Skill sources
| source | rows |
|---|---|
| project | 113737 |
| self_declared | 8014 |
| prior_experience | 7846 |
| training | 2624 |
| certification | 186 |
| academic | 32 |

## Top 20 skills
| skill | employees |
|---|---|
| SQL | 5559 |
| Python | 3864 |
| Git | 3770 |
| REST API Design | 3186 |
| JavaScript | 3144 |
| Docker | 2875 |
| Java | 2705 |
| Microsoft Azure | 2194 |
| Kubernetes | 2073 |
| AWS | 1806 |
| Agile/Scrum | 1779 |
| JIRA | 1754 |
| TypeScript | 1642 |
| Jenkins | 1467 |
| Azure DevOps | 1415 |
| Power BI | 1399 |
| Linux Administration | 1398 |
| Data Modeling | 1323 |
| Spring Boot | 1278 |
| PySpark | 1207 |

## Demands
| status | demands | positions |
|---|---|---|
| Cancelled | 148 | 829 |
| Fulfilled - External | 179 | 887 |
| Fulfilled - Internal | 373 | 1872 |
| Open | 90 | 464 |
