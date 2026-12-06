const ITEMS = ["Clinics", "Salons", "Coaching classes", "Spas", "Studios", "Dentists", "Gyms", "Consultants"];

export default function Marquee() {
  const row = [...ITEMS, ...ITEMS];
  return (
    <div className="overflow-hidden border-y border-[#E2D9CE] bg-[#FCFBF9] py-4" aria-hidden="true">
      <div className="marquee-track flex w-max gap-10 whitespace-nowrap">
        {row.concat(row).map((t, i) => (
          <span key={i} className="font-display text-xl font-semibold text-[#1B4332]/70 sm:text-2xl">
            {t} <span className="ml-10 text-[#C25934]">✦</span>
          </span>
        ))}
      </div>
    </div>
  );
}
