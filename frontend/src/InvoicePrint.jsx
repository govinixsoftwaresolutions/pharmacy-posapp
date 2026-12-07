import { API_BASE } from "./api.js";

const money = (value) => Number(value || 0).toFixed(2);

function companyAddress(company) {
  return [
    company.address_line1,
    company.address_line2,
    [company.city, company.district].filter(Boolean).join(", "),
    [company.state, company.pincode].filter(Boolean).join(" - "),
    company.country,
  ].filter(Boolean);
}

export default function InvoicePrint({ sale, company, products, customers = [] }) {
  if (!sale) return null;
  const format = company?.default_print_format || "A4";
  const invoiceNumber = `${company?.invoice_prefix || ""}${company?.invoice_prefix ? "-" : ""}${sale.sale_number}`;
  const productNames = new Map(products.map((product) => [product.id, product.name]));
  const customer = customers.find((entry) => entry.id === sale.customer_id);
  const address = company ? companyAddress(company) : [];

  return (
    <>
      <style>{`@media print { @page { size: ${format === "80mm" ? "80mm 200mm" : format === "58mm" ? "58mm 200mm" : `${format} portrait`}; margin: ${format.endsWith("mm") ? "3mm" : "12mm"}; } }`}</style>
      <article className={`print-invoice print-${format.toLowerCase()}`}>
        <header className="invoice-company">
          {company?.company_logo && (
            <img
              className="invoice-logo"
              src={`${API_BASE}/company-profile/logo/image`}
              alt=""
            />
          )}
          <h1>{company?.company_display_name || company?.company_name || "Company profile not configured"}</h1>
          {company?.company_display_name && company.company_name !== company.company_display_name && (
            <div>{company.company_name}</div>
          )}
          {address.map((line) => <div key={line}>{line}</div>)}
          <div>
            {[company?.phone_number, company?.mobile_number].filter(Boolean).join(" · ")}
            {company?.email ? ` · ${company.email}` : ""}
          </div>
          {company?.website && <div>{company.website}</div>}
          {company?.gstin && <div>GSTIN: {company.gstin}</div>}
          {company?.pan_number && <div>PAN: {company.pan_number}</div>}
          {company?.drug_license_number_1 && <div>Drug license: {company.drug_license_number_1}</div>}
          {company?.drug_license_number_2 && <div>Drug license: {company.drug_license_number_2}</div>}
          {company?.fssai_license_number && <div>FSSAI: {company.fssai_license_number}</div>}
        </header>

        <div className="invoice-title">
          <strong>TAX INVOICE</strong>
          <span>{invoiceNumber}</span>
          <span>{sale.sale_date}</span>
        </div>
        {(customer || sale.patient_name || sale.doctor_name || sale.prescription_number) && (
          <section className="invoice-customer">
            {customer && <div>Customer: {customer.name}{customer.phone ? ` · ${customer.phone}` : ""}</div>}
            {sale.patient_name && <div>Patient: {sale.patient_name}</div>}
            {sale.doctor_name && <div>Doctor: {sale.doctor_name}</div>}
            {sale.prescription_number && <div>Prescription: {sale.prescription_number}</div>}
          </section>
        )}

        <table className="invoice-items">
          <thead>
            <tr>
              <th>Medicine</th>
              <th>Qty</th>
              <th>Rate</th>
              <th>Tax</th>
              <th>Amount</th>
            </tr>
          </thead>
          <tbody>
            {sale.items.map((item) => (
              <tr key={item.id}>
                <td>
                  {productNames.get(item.product_id) || `Product ${item.product_id}`}
                  {item.taxes?.[0]?.hsn_code && <small>HSN {item.taxes[0].hsn_code}</small>}
                </td>
                <td>{item.quantity}</td>
                <td>₹{money(item.unit_price)}</td>
                <td>₹{money(item.tax_amount)}</td>
                <td>₹{money(item.line_total)}</td>
              </tr>
            ))}
          </tbody>
        </table>

        <section className="invoice-totals">
          <div><span>Subtotal</span><strong>₹{money(sale.subtotal)}</strong></div>
          <div><span>Discount</span><strong>₹{money(sale.discount_amount)}</strong></div>
          <div><span>CGST / SGST</span><strong>₹{money(sale.cgst_amount)} / ₹{money(sale.sgst_amount)}</strong></div>
          <div><span>IGST</span><strong>₹{money(sale.igst_amount)}</strong></div>
          <div><span>Total tax</span><strong>₹{money(sale.tax_amount)}</strong></div>
          <div className="invoice-grand-total"><span>Grand total</span><strong>₹{money(sale.total_amount)}</strong></div>
          <div><span>Paid</span><strong>₹{money(sale.amount_paid)}</strong></div>
          <div><span>Balance</span><strong>₹{money(sale.balance_amount)}</strong></div>
        </section>

        {company?.terms_and_conditions && (
          <section className="invoice-terms">
            <strong>Terms and conditions</strong>
            <p>{company.terms_and_conditions}</p>
          </section>
        )}
        {company?.invoice_footer && <footer className="invoice-footer">{company.invoice_footer}</footer>}
      </article>
    </>
  );
}
