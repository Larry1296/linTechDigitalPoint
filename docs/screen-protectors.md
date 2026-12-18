# Screen protectors

`/admin/cyber/protectors`: type the customer's phone and see which protectors fit, where they are, how many are left and
the price. A protector is a normal stock item (its code is the SKU), so the till, stock pages and books use the same stock
and prices. The selling price includes fitting: sell the product at the till, and record a fitting service only for a
customer who brings their own protector.

- **Who**: anyone with the Services page searches and taps "Fits" / "Doesn't fit" (kept with name, time and what it was
  before; the person who tapped it, or the owner, can undo the latest). Only the owner or an admin adds, edits, imports,
  removes phones and sees buying price and profit; the API refuses everyone else.
- **Broken during fitting**: a stock adjustment, "Damaged item", never a sale. It needs the stock adjustment permission
  (`inventory.adjust_stock`), which an employee has when the owner ticks their Products page.
- **Search** (`apps/cyber/phones.py`): case, spaces, hyphens and slashes do not matter; "+" and 4G/5G do. A brand that is
  typed must match. Xiaomi also finds Redmi and Poco, Vivo finds iQOO; Redmi alone finds Redmi only.

## Import format

One object, or a list of them. Everything is checked and shown first, then saved together or not at all.

```json
{
  "code": "SP-001",
  "name": "Example glass",
  "brand": "Example",
  "type": "11D",
  "notch_style": "waterdrop",
  "buying_price": 50,
  "selling_price": 150,
  "quantity": 10,
  "low_stock_level": 2,
  "storage_location": "Drawer 2, box 3",
  "notes": "",
  "is_active": true,
  "compatibility": [
    {"brand": "Tecno", "models": ["Spark 8C", "Spark 9"], "status": "printed"},
    {"brand": "Samsung", "models": [{"name": "A03s", "aliases": ["A037"]}], "status": "unclear", "note": "Camera cut-out is tight"}
  ]
}
```

- `status`: `printed`, `unclear`, `confirmed` or `does_not_fit`. A model may also carry its own `brand`.
- A new code needs `name`, `quantity`, `buying_price` and `selling_price`; its quantity is opening stock (already owned).
- For a code already there, anything missing, null or empty stays as it is; only an explicit 0 is zero, with a warning. (In the edit form, emptying
  quantity, buying price or selling price is an error.)
- A different `quantity` is a count: fewer is recorded as a loss, more as found stock. Deliveries belong in Receive stock.
- `add_quantity` instead of `quantity` adds that many to what is there (5 and `"add_quantity": 3` make 8), as stock already owned at
  the buying price: for sorting a mixed-up pile. Both together is an error. The same list saved twice is warned about.
- A different `buying_price` is for units added from then on, and for stock that had none. Past profit does not change.
- `confirmed` and `does_not_fit` already in the shop are never changed, and no phone is removed.
- A code that belongs to a product that is not a screen protector is an error; that product is not touched.
- If anything changed between the check and the save (an item sold), nothing is saved and it is checked again.
