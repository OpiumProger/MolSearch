# PubMed

Найти метаданные публикации по PMID. Для запуска нужны Bash и curl.

### Найти метаданные публикации по PMID

Из каталога `Материалы_радара` выполните:

```bash
bash запросы/pubmed.sh > pubmed-повтор.json
```

Замените id в esummary.fcgi на PMID. Если известен только DOI, сначала запросите esearch.fcgi с db=pubmed, retmode=json и term с DOI в поле [AID]. Передайте найденный id в esummary.

Читайте result.uids, затем result[PMID].articleids, title и pubdate. PubMed и Europe PMC могут описывать одну публикацию.

[Файл запроса](../запросы/pubmed.sh) · [Сохранённый результат](../результаты/pubmed.json)

[Официальная документация или каталог](https://www.ncbi.nlm.nih.gov/books/NBK25497/) · [Все источники](../Навигатор.md)
