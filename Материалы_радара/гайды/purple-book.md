# FDA Purple Book

Найти клеточный продукт Provenge в месячном файле. Для запуска нужны Bash и curl. Для отбора строк нужен Python 3.

### Найти клеточный продукт Provenge в месячном файле

Из каталога `Материалы_радара` выполните:

```bash
bash запросы/purple-book.sh > purple-book-повтор.json
```

Выберите месяц в Download Purple Book Data, скопируйте ссылку CSV в запрос. После загрузки скрипт находит второй заголовок BLA Number (полный перечень) и отбирает BLA 125197. Для другого продукта замените номер.

Проверьте BLA, Proprietary Name, Proper Name, Licensure и Approval Date. Верхний блок месячных изменений повторяет часть записей полного перечня.

[Файл запроса](../запросы/purple-book.sh) · [Сохранённый результат](../результаты/purple-book.json)

[Официальная документация или каталог](https://www.accessdata.fda.gov/scripts/purplebooksearch/index.cfm?event=downloads) · [Все источники](../Навигатор.md)
