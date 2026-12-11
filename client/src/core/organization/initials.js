export function businessInitials(name = "") {
  let words = name.split(/[^A-Za-z0-9]+/).filter(Boolean);
  // A joined-up name such as "LinTechDigitalPoint" is split at its capitals.
  if (words.length === 1) words = words[0].replace(/([a-z])([A-Z])/g, "$1 $2").split(" ");
  return (words.length > 1 ? words[0][0] + words[1][0] : (words[0] || "?").slice(0, 2)).toUpperCase();
}
