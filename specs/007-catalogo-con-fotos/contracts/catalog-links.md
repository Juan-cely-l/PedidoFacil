# Contrato: enlaces y pedidos del catálogo (parte A)

`app/services/catalog_links.py` y `app/services/catalog_orders.py`. Igual que
`app/services/quotes.py`, no importan FastAPI, Starlette, Jinja2, `app.config` ni `app.db`, así que
el bot, la página y un canal futuro los llaman igual (ADR 0006). Las decisiones están en
[research](../research.md) R1, R5, R6 y R7.

## Enlaces

```text
LINK_LIFETIME = timedelta(hours=23)          # FR-004
LINK_MAX_QUOTES = 5                          # FR-012

issue_link(session, *, business_id, channel: Literal["telegram", "whatsapp"], chat_ref: str,
           customer_username: str | None, now: datetime) -> str      # el token, una sola vez
resolve_link(session, token: str, *, now: datetime) -> CatalogLink | None
purge_expired_links(session, *, now: datetime) -> int                # filas borradas
```

- **`issue_link`**: borra primero los enlaces vencidos y luego crea uno nuevo. Guarda solo
  `sha256(token)`. Devuelve el token, que no se puede volver a obtener.
- **`resolve_link`**: borra los vencidos y devuelve el enlace vigente, o `None` si el token está
  vencido, no existe o tiene un formato inválido. Los tres casos son indistinguibles.
- **Logs**: ninguna de las tres funciones registra el token, el hash, el chat ni el usuario.

## Selección y pedido

```text
parse_selection(values: list[str]) -> CatalogSelection   # «7», «7:3», con «x<cantidad>»; ≤ 30
price_selection(session, selection, *, business_id) -> PricedSelection
    # líneas con etiqueta y precio de list_quotable_items, total en pesos enteros, ítems que ya no están

place_catalog_order(session, link: CatalogLink, selection, *, seen_total: int, order_key: str,
                    delivery: DeliveryInput, now: datetime) -> CatalogOrderResult
```

`place_catalog_order` hace todo en una sola transacción y en este orden:

1. Si ya existe una cotización del negocio con ese `order_key` → `AlreadyPlaced(quote)`. Va
   primero (decisión del autor, 2026-12-23): reintentar un pedido ya guardado nunca cuenta como un
   pedido nuevo ni se rechaza por el límite o por un precio que cambió después.
2. Selección vacía → `EmptySelection()`.
3. Algún ítem ya no es cotizable → `ItemsUnavailable(labels)`.
4. El total vigente es distinto de `seen_total` → `PriceChanged(total)`.
5. El contador del enlace sube de forma atómica (`UPDATE … WHERE quote_count < 5 AND expires_at >
   now RETURNING`). Si no devuelve fila → `LinkLimitReached()`.
6. Se pide `next_quote_number` y se guarda la cotización:
   - `origin = 'catalogo'`, `ai_outcome = 'not_used'`, `order_key` y `catalog_link_id` (sin llave foránea);
   - todas las líneas `lista`, con la etiqueta y el precio del catálogo vigente;
   - la entrega validada como `DeliveryInput`.
7. Si dos pedidos con el mismo `order_key` llegaron a la vez y la restricción única rechaza el
   segundo → rollback (también del contador y del número) y `AlreadyPlaced(quote existente)`.
8. Si todo sale bien → `CatalogQuoteSaved(quote, channel, chat_ref, customer_username)`.

- **IA**: nunca se consulta, y funciona con la IA desactivada (FR-010, SC-003). El módulo no
  importa `pydantic_ai`, `app.services.quote_ai` ni `app.services.quotes`, y una prueba de
  arquitectura lo comprueba.
- **Precios**: salen de `list_quotable_items` del negocio del enlace (FR-009, FR-021). Ningún
  precio ni total llega del formulario, salvo `seen_total`, que solo compara.

## Textos al cliente (`app/services/telegram_replies.py`, funciones puras)

```text
start_text(*, has_catalog: bool) -> str        # sin comandos (FR-001)
NO_ORDER_TEXT                                  # sin comandos
catalog_summary_text(quote: Quote) -> str      # el resumen que llega al chat y que muestra la página
ai_failed(quote: Quote) -> bool                # ai_outcome no es ok ni not_used (R7)
owner_notice(quote, base_url, *, customer_username, channel_label: str) -> str | None
    # con not_used nunca dice «la IA no pudo procesarla» (R7)
```

El texto del resumen y la página usan el mismo `quote_total(quote)` (SC-004).
