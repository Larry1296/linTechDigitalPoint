import { useAuth } from "../core/auth/AuthContext";
import { LogoImage } from "./LogoImage";

// The business's own heading on anything printed or saved as PDF from a page: its logo, name and contacts, so the
// paper always shows whose it is. Hidden on screen; the page's print styles show it.
export function PrintLetterhead({ title }) {
  const organization = useAuth().user?.organization;
  if (!organization) return null;
  const address = String(organization.address || "").split(/\s+/).filter(Boolean).join(" ");
  const contacts = [organization.phone, organization.email, address].filter(Boolean).join(" · ");
  return <div className="printLetterhead" data-testid="print-letterhead">
    {organization.logo_url && <LogoImage className="printLetterheadLogo" slot="receipt" src={organization.logo_url} alt="" />}
    <div>
      <strong>{organization.name}</strong>
      {contacts && <span>{contacts}</span>}
      {title && <em>{title}</em>}
    </div>
  </div>;
}
