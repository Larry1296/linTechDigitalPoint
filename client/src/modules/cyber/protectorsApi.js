import { api } from "../../core/api/client";

const AT = "/api/v1/cyber/protectors/";
const post = (path, body, options) => api(AT + path, { method: "POST", body: JSON.stringify(body), ...options });

export const searchProtectors = (text, signal) => api(`${AT}search/?q=${encodeURIComponent(text)}`, { signal });
export const getProtectors = () => api(AT);
export const getProtector = (id) => api(`${AT}${id}/`);
export const getFitChanges = () => api(`${AT}changes/`);
export const setFit = (id, phone, fits) => post(`${id}/fit/`, { phone, fits });
export const undoFit = (change) => post(`changes/${change}/undo/`, {});
export const recordDamaged = (id, body) => post(`${id}/damaged/`, body);
export const removePhone = (id, phone) => api(`${AT}${id}/phones/${phone}/`, { method: "DELETE" });
// Nothing is saved by a check: it only says what saving would do. form: an empty box clears what was there.
export const checkProtectors = (data, form = false) => post("import/", { data, form }, { lookOnly: true });
export const saveProtectors = (data, seen, form = false) => post("import/", { data, seen, form, commit: true });
export const savePhoto = (product, file) => {
  const body = new FormData();
  body.append("display_image", file);
  return api(`/api/v1/catalog/products/${product}/display-image/`, { method: "POST", body });
};

export const FITS = { printed: "Printed on the packet", confirmed: "Confirmed", unclear: "Test fit first", does_not_fit: "Doesn't fit" };
