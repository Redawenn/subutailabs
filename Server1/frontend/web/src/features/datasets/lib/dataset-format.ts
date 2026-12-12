export function ddmmyyyyToDateInput(raw: string): string {
  const [day, month, year] = String(raw || "").split(".");
  if (day?.length !== 2 || month?.length !== 2 || year?.length !== 4) {
    return "";
  }
  return `${year}-${month}-${day}`;
}

export function dateInputToDDMMYYYY(raw: string): string {
  const [year, month, day] = String(raw || "").split("-");
  if (day?.length !== 2 || month?.length !== 2 || year?.length !== 4) {
    return "";
  }
  return `${day}.${month}.${year}`;
}

export function formatRows(value: number): string {
  return new Intl.NumberFormat("en-US").format(value || 0);
}
