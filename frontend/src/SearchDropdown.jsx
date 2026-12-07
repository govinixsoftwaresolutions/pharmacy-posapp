import { useEffect, useState } from "react";

export default function SearchDropdown({
  label,
  items,
  value,
  valueOf,
  labelOf,
  onChange,
  placeholder = "Search or select…",
  required = false,
  onCreate,
}) {
  const listId = `options-${label.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
  const [search, setSearch] = useState("");
  const currentLabel =
    items.find((item) => String(valueOf(item)) === String(value)) || null;

  useEffect(() => {
    if (currentLabel) setSearch(labelOf(currentLabel));
  }, [value, items]);

  return (
    <label className="field">
      <span>
        {label} {required && <i>*</i>}
      </span>
      <input
        list={listId}
        value={currentLabel ? labelOf(currentLabel) : search}
        placeholder={placeholder}
        onChange={(event) => {
          const text = event.target.value;
          setSearch(text);
          const option = items.find(
            (item) => labelOf(item).toLowerCase() === text.toLowerCase(),
          );
          onChange(option ? valueOf(option) : "");
        }}
        onBlur={() => {
          if (!currentLabel) setSearch("");
        }}
        required={required}
      />
      <datalist id={listId}>
        {items.map((item) => (
          <option key={valueOf(item)} value={labelOf(item)} />
        ))}
      </datalist>
      {onCreate && (
        <button type="button" className="dropdown-create" onClick={onCreate}>
          + Add new {label.toLowerCase()}
        </button>
      )}
    </label>
  );
}
