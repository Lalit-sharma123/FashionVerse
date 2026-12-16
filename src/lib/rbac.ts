export type UserRole =
  | 'user'
  | 'creator'
  | 'brand'
  | 'stylist'
  | 'agency'
  | 'moderator'
  | 'admin';

export type Permission =
  | 'posts:write'
  | 'wardrobe:use'
  | 'ai:use'
  | 'creator:apply'
  | 'creator:monetize'
  | 'brand:manage'
  | 'campaigns:create'
  | 'stylist:manage'
  | 'moderation:act'
  | 'admin:full';

export const ROLE_PERMISSIONS: Record<UserRole, Permission[]> = {
  user: ['posts:write', 'wardrobe:use', 'ai:use', 'creator:apply'],
  creator: ['posts:write', 'wardrobe:use', 'ai:use', 'creator:apply', 'creator:monetize'],
  brand: ['posts:write', 'wardrobe:use', 'ai:use', 'brand:manage', 'campaigns:create'],
  stylist: ['posts:write', 'wardrobe:use', 'ai:use', 'stylist:manage', 'creator:monetize'],
  agency: ['posts:write', 'ai:use', 'brand:manage', 'campaigns:create'],
  moderator: ['posts:write', 'wardrobe:use', 'ai:use', 'moderation:act'],
  admin: [
    'posts:write',
    'wardrobe:use',
    'ai:use',
    'creator:apply',
    'creator:monetize',
    'brand:manage',
    'campaigns:create',
    'stylist:manage',
    'moderation:act',
    'admin:full',
  ],
};

export function hasPermission(role: string, permission: Permission): boolean {
  const perms = ROLE_PERMISSIONS[role as UserRole] ?? ROLE_PERMISSIONS.user;
  return perms.includes(permission) || perms.includes('admin:full');
}
