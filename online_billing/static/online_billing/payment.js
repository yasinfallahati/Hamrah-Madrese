(() => {
  const form = document.querySelector("[data-online-payment]");
  if (!form) return;
  const plan = form.elements.namedItem("plan");
  const days = form.elements.namedItem("days");
  const total = form.querySelector("output");
  const copy = form.querySelector("[data-copy-online-amount]");
  if (!plan || !days || !total) return;
  const digits = new Intl.NumberFormat("fa-IR");
  const latinDigits = (text) => text.trim().replace(/[۰-۹٠-٩]/g, (digit) =>
    String(digit.charCodeAt(0) - (digit >= "۰" ? 1776 : 1632)),
  );
  const update = () => {
    const value = latinDigits(days.value);
    const daily = plan.value === "daily";
    days.disabled = !daily;
    days.required = daily;
    if (copy) {
      copy.disabled = true;
      copy.dataset.copy = "";
    }
    if (daily && (!/^\d{1,3}$/.test(value) || +value < 1 || +value > +form.dataset.maxDays)) {
      total.textContent = "تعداد روز معتبر را وارد کنید";
      return;
    }
    const amount = daily ? +value * +form.dataset.dailyAmount : +form.dataset.monthlyAmount;
    total.textContent = digits.format(amount) + " تومان";
    if (copy) {
      copy.dataset.copy = String(amount);
      copy.disabled = false;
    }
  };
  form.addEventListener("input", update);
  form.addEventListener("change", update);
  update();
})();
