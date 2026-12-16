"""Permission catalog and default role matrix.

The database (roles / permissions / role_permissions / user_roles) is the source of truth at runtime;
admins can change role permissions through the API. This module only defines the catalog and the
defaults that `bootstrap_rbac` seeds. Authorization is always checked server-side against the DB —
the client never supplies a role.
"""

from __future__ import annotations

PERMISSIONS: dict[str, str] = {
    # --- everyone with an account
    "profile:update": "Edit own profile, preferences and privacy",
    "posts:create": "Create, edit and delete own posts",
    "comments:create": "Comment and reply",
    "social:engage": "Like, react, follow, bookmark, share",
    "wardrobe:manage": "Use the digital wardrobe, outfits and planner",
    "ai:use": "Use AI stylist features (subject to plan limits)",
    "communities:create": "Create communities",
    "communities:participate": "Join communities and post in them",
    "challenges:participate": "Enter challenges and vote in battles",
    "messages:send": "Send direct and group messages",
    "reports:create": "Report content and accounts",
    "subscriptions:manage": "Purchase and manage own subscriptions",
    "products:browse": "Browse, review and wishlist products",
    "bookings:create": "Book stylist services",
    "verification:apply": "Apply for creator/stylist/brand verification",
    # --- creators
    "creator:dashboard": "Access creator dashboard and analytics",
    "campaigns:apply": "Apply to brand campaigns and manage collaborations as creator",
    "affiliate:links": "Create affiliate links and tag products",
    "payouts:request": "Request payouts of earned balance",
    "creator:services": "Offer paid styling services / sponsored content",
    # --- brands
    "brand:manage": "Manage brand profile and team",
    "products:manage": "Manage product catalog",
    "campaigns:manage": "Create and manage campaigns, review applications and deliverables",
    "creators:discover": "Search and invite creators",
    "ads:manage": "Manage sponsored posts and ad campaigns",
    "billing:manage": "Manage billing, invoices and brand subscriptions",
    "affiliate:programs": "Manage affiliate programs for own products",
    # --- stylists
    "stylist:manage": "Manage stylist profile, services, availability and bookings",
    # --- agencies
    "agency:manage": "Manage agency clients, team and client campaigns",
    # --- staff
    "moderation:review": "Review reported content and accounts",
    "moderation:act": "Remove content and restrict accounts",
    "moderation:suspend": "Suspend or ban accounts",
    "disputes:handle": "Handle disputes",
    "support:handle": "Handle support tickets",
    "admin:dashboard": "View the admin dashboard and platform analytics",
    "admin:users": "Manage users and account roles",
    "admin:roles": "Manage roles and permissions",
    "admin:verifications": "Review creator/brand/stylist verifications",
    "admin:finance": "View financial data, payments, reconciliation",
    "admin:finance:write": "Approve payouts, issue refunds, adjust commissions",
    "admin:settings": "Configure plans, fees, limits, challenges and announcements",
    "admin:audit": "Read audit logs",
    "admin:campaigns": "Monitor and intervene in campaigns",
}

_BASE_USER = [
    "profile:update", "posts:create", "comments:create", "social:engage", "wardrobe:manage", "ai:use",
    "communities:create", "communities:participate", "challenges:participate", "messages:send",
    "reports:create", "subscriptions:manage", "products:browse", "bookings:create", "verification:apply",
]

DEFAULT_ROLES: dict[str, tuple[str, list[str]]] = {
    "user": ("Normal fashion enthusiast", _BASE_USER),
    "creator": (
        "Fashion creator / influencer",
        [*_BASE_USER, "creator:dashboard", "campaigns:apply", "affiliate:links", "payouts:request",
         "creator:services"],
    ),
    "brand": (
        "Fashion brand / business",
        [*_BASE_USER, "brand:manage", "products:manage", "campaigns:manage", "creators:discover",
         "ads:manage", "billing:manage", "affiliate:programs"],
    ),
    "stylist": (
        "Professional stylist",
        [*_BASE_USER, "stylist:manage", "payouts:request"],
    ),
    "agency": (
        "Marketing agency",
        [*_BASE_USER, "agency:manage", "campaigns:manage", "creators:discover", "ads:manage",
         "billing:manage"],
    ),
    "moderator": (
        "Content moderator",
        [*_BASE_USER, "moderation:review", "moderation:act", "disputes:handle"],
    ),
    "support": ("Support staff", [*_BASE_USER, "support:handle", "moderation:review"]),
    "admin": ("Platform administrator", list(PERMISSIONS)),
}

# The role every account receives, and the role granted when an account type is approved.
DEFAULT_ROLE = "user"
ACCOUNT_TYPE_ROLE = {
    "user": "user",
    "creator": "creator",
    "brand": "brand",
    "stylist": "stylist",
    "agency": "agency",
    "moderator": "moderator",
    "support": "support",
    "admin": "admin",
}
