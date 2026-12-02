# EPO OPS

**Где искать.** [EPO OPS](https://www.epo.org/en/searching-for-patents/data/web-services/ops)

**Что ввести.** `GET https://ops.epo.org/3.2/rest-services/published-data/publication/epodoc/EP3263095/biblio`

Зарегистрируйте приложение в OPS. Обменяйте выданные client ID и secret на access token через POST https://ops.epo.org/3.2/auth/accesstoken с HTTP Basic и grant_type=client_credentials. Выполните GET из файла запроса с Authorization: Bearer и Accept: application/xml. Секреты храните локально.

При наличии токена:

```bash
curl -fsS -H "Authorization: Bearer $OPS_ACCESS_TOKEN" -H 'Accept: application/xml' \
  'https://ops.epo.org/3.2/rest-services/published-data/publication/epodoc/EP3263095/biblio'
```


**Что сохранить.** номер публикации, заявка, приоритет, заявитель; для семейства запросить family.

**Результат проверки.** Для каждого нового номера меняйте EP3263095. В этой проверке учётных данных OPS не было. Открытый пример по номеру доступен в гайде Google Patents. [Источник проверки](https://www.epo.org/en/searching-for-patents/data/web-services/ops)

[Параметры запроса](../запросы/epo.json) · [Сохранённый результат](../результаты/epo.json) · [Все источники](../Навигатор.md)
