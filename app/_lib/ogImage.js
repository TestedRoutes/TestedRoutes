// The site-wide link-preview (Open Graph) picture: what a messenger or social
// app shows when a testedroutes.com link is shared and the page has no image
// of its own. It lives in content/brand with the other brand pictures rather
// than in public/ (founder 2027-01-01: picture assets belong in content/, and
// public/ is only for files that must keep a verbatim URL). A static import
// gives it a content-hashed /_next/static/media URL, which also means a new
// picture gets a new URL, so crawlers do not keep serving the old one from
// their cache. metadataBase in app/(site)/layout.jsx makes the URL absolute.
import ogDefault from "../../content/brand/og-default.jpg";

export const DEFAULT_OG = ogDefault.src;
export const DEFAULT_OG_WIDTH = ogDefault.width;
export const DEFAULT_OG_HEIGHT = ogDefault.height;
