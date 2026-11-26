# Novartis Investor Relations

Продажи Pluvicto за финансовый год. Для запуска нужны Bash и curl. Для извлечения HTML-таблицы нужен Python 3 с lxml.

### Продажи Pluvicto за финансовый год

Из каталога `Материалы_радара` выполните:

```bash
bash запросы/novartis.sh > novartis-повтор.json
```

Выберите Full year 2025 product sales и строку Pluvicto. Параметры --table-heading и --product задают период и бренд. Сохраняйте заголовок таблицы и его единицы.

1 994 млн USD — мировые чистые продажи бренда за 2025 год. Для российского прогноза нужны отдельные данные по когорте, доступу и цене.

[Файл запроса](../запросы/novartis.sh) · [Сохранённый результат](../результаты/novartis.json)

[Официальная документация или каталог](https://www.novartis.com/investors/financial-data/product-sales) · [Все источники](../Навигатор.md)
