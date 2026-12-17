/**
 * Extra demo products so catalogue features (Explore, the Shopping Assistant, Occasion Planner)
 * have enough choice to be meaningful. Idempotent: inserts only names that are not there yet,
 * and only for the seeded demo brand. Merchant links point at the brand's .example domain.
 */
import { and, eq, inArray } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { brands, products } from '../db/schema.ts';

const IMG = {
  festive: '/src/assets/images/look_festive_silk_1797397570962.jpg',
  minimal: '/src/assets/images/look_minimal_monochrome_1797397571025.jpg',
  street: '/src/assets/images/look_streetwear_mumbai_1797397570570.jpg',
  bag: '/src/assets/images/product_sculptural_bag_1797397571543.jpg',
  trench: '/src/assets/images/product_silk_trench_1797397571676.jpg',
};

type DemoProduct = Omit<typeof products.$inferInsert, 'brandId' | 'merchantUrl'> & { slug: string };

const DEMO_PRODUCTS: DemoProduct[] = [
  { slug: 'mulmul-anarkali', name: 'Rosewater Mulmul Anarkali Kurta Set', category: 'Ethnic Wear', priceInr: 6400, discountPct: 20, colors: ['Blush Pink', 'Ivory'], sizes: ['XS', 'S', 'M', 'L', 'XL'], imageUrl: IMG.festive, clicksCount: 233, description: 'Breathable cotton mulmul anarkali with gota trims and a sheer dupatta. Light enough for day functions, mehendi and haldi.' },
  { slug: 'kanjeevaram-saree', name: 'Temple Border Kanjeevaram Silk Saree', category: 'Sarees', priceInr: 21500, discountPct: 0, colors: ['Maroon', 'Antique Gold'], sizes: ['Free Size'], imageUrl: IMG.festive, clicksCount: 301, description: 'Pure mulberry silk saree with a zari temple border, woven for weddings, receptions and Diwali pujas. Blouse piece included.' },
  { slug: 'mirror-lehenga', name: 'Midnight Mirror-Work Lehenga Set', category: 'Ethnic Wear', priceInr: 28900, discountPct: 10, colors: ['Navy Blue', 'Silver'], sizes: ['S', 'M', 'L'], imageUrl: IMG.festive, clicksCount: 188, description: 'Georgette lehenga with hand-placed mirror work and a cropped blouse. Made for sangeet nights and cocktail receptions.' },
  { slug: 'chanderi-kurta', name: 'Sage Chanderi Straight Kurta', category: 'Ethnic Wear', priceInr: 3200, discountPct: 0, colors: ['Sage Green', 'Ivory'], sizes: ['XS', 'S', 'M', 'L', 'XL', 'XXL'], imageUrl: IMG.festive, clicksCount: 142, description: 'Lightweight chanderi kurta with a mandarin collar. Easy for office Fridays, pujas and festive lunches.' },
  { slug: 'nehru-jacket', name: 'Ink Raw-Silk Nehru Jacket', category: 'Ethnic Wear', priceInr: 5600, discountPct: 15, colors: ['Ink Blue', 'Black'], sizes: ['S', 'M', 'L', 'XL', 'XXL'], imageUrl: IMG.festive, clicksCount: 167, description: 'Menswear raw-silk bandhgala-style Nehru jacket to layer over a kurta for weddings, sangeet and festive evenings.' },
  { slug: 'linen-shirt', name: 'Coastal Linen Camp-Collar Shirt', category: 'Shirts', priceInr: 2900, discountPct: 10, colors: ['White', 'Sky Blue'], sizes: ['S', 'M', 'L', 'XL', 'XXL'], imageUrl: IMG.street, clicksCount: 256, description: 'Breathable pure linen shirt with a relaxed camp collar. Cool for humid summers, beach holidays and weekend brunch.' },
  { slug: 'poplin-shirt', name: 'Crisp Poplin Tailored Shirt', category: 'Shirts', priceInr: 2400, discountPct: 0, colors: ['White', 'Pale Blue'], sizes: ['XS', 'S', 'M', 'L', 'XL'], imageUrl: IMG.minimal, clicksCount: 219, description: 'Sharp cotton poplin shirt with a tailored fit. A work-wardrobe basic for office days, presentations and interviews.' },
  { slug: 'wide-trousers', name: 'Charcoal Wide-Leg Pleated Trousers', category: 'Trousers', priceInr: 4200, discountPct: 0, colors: ['Charcoal', 'Black'], sizes: ['26', '28', '30', '32', '34'], imageUrl: IMG.minimal, clicksCount: 175, description: 'High-rise wide-leg trousers with front pleats in a wrinkle-resistant blend. Polished for office and comfortable for travel.' },
  { slug: 'straight-jeans', name: 'Indigo Straight-Fit Organic Jeans', category: 'Jeans', priceInr: 3500, discountPct: 20, colors: ['Indigo', 'Light Wash'], sizes: ['26', '28', '30', '32', '34', '36'], imageUrl: IMG.street, clicksCount: 290, description: 'Mid-rise straight jeans in organic cotton denim. Everyday casual staple for college, weekends and travel.' },
  { slug: 'slip-dress', name: 'Champagne Satin Slip Dress', category: 'Dresses', priceInr: 5900, discountPct: 0, colors: ['Champagne', 'Black'], sizes: ['XS', 'S', 'M', 'L'], imageUrl: IMG.minimal, clicksCount: 312, description: 'Bias-cut satin midi slip dress. Dress it up for cocktail parties and date nights, or layer a blazer for dinner.' },
  { slug: 'floral-midi', name: 'Marigold Floral Tiered Midi Dress', category: 'Dresses', priceInr: 3800, discountPct: 25, colors: ['Mustard Yellow', 'White'], sizes: ['XS', 'S', 'M', 'L', 'XL'], imageUrl: IMG.festive, clicksCount: 205, description: 'Cotton voile tiered midi with a floral print. Breezy for summer brunches, vacations and day outings.' },
  { slug: 'shirt-dress', name: 'Olive Utility Shirt Dress', category: 'Dresses', priceInr: 4500, discountPct: 0, colors: ['Olive Green'], sizes: ['S', 'M', 'L', 'XL'], imageUrl: IMG.street, clicksCount: 121, description: 'Belted utility shirt dress in cotton twill with deep pockets. Smart-casual for office, travel and weekend plans.' },
  { slug: 'rib-top', name: 'Essential Ribbed Knit Top', category: 'Tops', priceInr: 1490, discountPct: 0, colors: ['Black', 'White', 'Beige'], sizes: ['XS', 'S', 'M', 'L', 'XL'], imageUrl: IMG.minimal, clicksCount: 344, description: 'Soft stretch ribbed top with a square neck. A minimal basic to layer under blazers or wear with jeans.' },
  { slug: 'graphic-tee', name: 'Bombay Skyline Oversized Tee', category: 'Tops', priceInr: 1290, discountPct: 10, colors: ['Black', 'Off White'], sizes: ['S', 'M', 'L', 'XL', 'XXL'], imageUrl: IMG.street, clicksCount: 402, description: 'Heavyweight oversized cotton tee with a skyline print. Streetwear essential for college and casual hangouts.' },
  { slug: 'puffer', name: 'Recycled Nylon Cropped Puffer', category: 'Jackets', priceInr: 7900, discountPct: 30, colors: ['Black', 'Olive Green'], sizes: ['XS', 'S', 'M', 'L', 'XL'], imageUrl: IMG.street, clicksCount: 158, description: 'Warm, water-resistant cropped puffer in recycled nylon. Built for Delhi winters, hill trips and cold travel.' },
  { slug: 'rain-shell', name: 'Monsoon Packable Rain Shell', category: 'Jackets', priceInr: 3900, discountPct: 0, colors: ['Yellow', 'Navy Blue'], sizes: ['S', 'M', 'L', 'XL'], imageUrl: IMG.trench, clicksCount: 97, description: 'Waterproof, breathable hooded shell that packs into its pocket. Made for monsoon commutes and treks.' },
  { slug: 'white-sneakers', name: 'Cloud White Leather Sneakers', category: 'Footwear', priceInr: 4990, discountPct: 0, colors: ['White'], sizes: ['UK 4', 'UK 5', 'UK 6', 'UK 7', 'UK 8', 'UK 9', 'UK 10'], imageUrl: IMG.minimal, clicksCount: 381, description: 'Minimal low-top leather sneakers with a cushioned sole. Comfortable everyday shoes for travel, college and casual Fridays.' },
  { slug: 'block-heels', name: 'Gold Block-Heel Strappy Sandals', category: 'Footwear', priceInr: 3600, discountPct: 15, colors: ['Antique Gold'], sizes: ['UK 3', 'UK 4', 'UK 5', 'UK 6', 'UK 7', 'UK 8'], imageUrl: IMG.festive, clicksCount: 166, description: 'Metallic block heels you can dance in all night. Pairs with lehengas, sarees and party dresses.' },
  { slug: 'kolhapuri', name: 'Tan Handcrafted Kolhapuri Flats', category: 'Footwear', priceInr: 1800, discountPct: 0, colors: ['Tan', 'Brown'], sizes: ['UK 4', 'UK 5', 'UK 6', 'UK 7', 'UK 8', 'UK 9'], imageUrl: IMG.festive, clicksCount: 140, description: 'Vegetable-tanned leather Kolhapuris made by artisans. Comfortable with kurtas, mehendi outfits and summer dresses.' },
  { slug: 'laptop-tote', name: 'Structured Laptop Work Tote', category: 'Bags', priceInr: 8900, discountPct: 10, colors: ['Black', 'Cognac Brown'], sizes: ['One Size'], imageUrl: IMG.bag, clicksCount: 228, description: 'Structured leather tote with a padded sleeve that fits a 15-inch laptop. Professional bag for office and work travel.' },
  { slug: 'potli', name: 'Embroidered Zari Potli Bag', category: 'Bags', priceInr: 2200, discountPct: 0, colors: ['Antique Gold', 'Maroon'], sizes: ['One Size'], imageUrl: IMG.festive, clicksCount: 131, description: 'Hand-embroidered potli with a drawstring and pearl handle. Festive accessory for weddings, Diwali and sangeet.' },
  { slug: 'crossbody', name: 'Mini Canvas Crossbody Bag', category: 'Bags', priceInr: 1600, discountPct: 0, colors: ['Beige', 'Black'], sizes: ['One Size'], imageUrl: IMG.bag, clicksCount: 210, description: 'Hands-free cotton canvas crossbody for phone, keys and cards. Easy for travel, college and casual days out.' },
  { slug: 'jhumkas', name: 'Oxidised Silver Statement Jhumkas', category: 'Jewellery', priceInr: 1200, discountPct: 0, colors: ['Silver'], sizes: ['One Size'], imageUrl: IMG.festive, clicksCount: 265, description: 'Lightweight oxidised silver jhumkas. A finishing touch for kurtas, sarees and festive outfits; a popular gift.' },
  { slug: 'kundan-set', name: 'Kundan Choker and Earring Set', category: 'Jewellery', priceInr: 6800, discountPct: 10, colors: ['Antique Gold', 'Green'], sizes: ['One Size'], imageUrl: IMG.festive, clicksCount: 119, description: 'Gold-plated kundan choker with matching earrings. Bridal-party and wedding-guest jewellery.' },
  { slug: 'silk-scarf', name: 'Hand-Painted Silk Scarf', category: 'Accessories', priceInr: 2600, discountPct: 0, colors: ['Teal', 'Rust'], sizes: ['One Size'], imageUrl: IMG.minimal, clicksCount: 88, description: 'Pure silk twill scarf with a hand-painted print. Wear it with workwear or gift it; comes in a gift box.' },
];

let ensured = false;

export async function ensureDemoCatalog(): Promise<void> {
  if (ensured) return;
  const [kora] = await db.select().from(brands).where(eq(brands.slug, 'kora-atelier')).limit(1);
  if (!kora) return; // the base seed has not run yet
  const names = DEMO_PRODUCTS.map((p) => p.name);
  const existing = await db
    .select({ name: products.name })
    .from(products)
    .where(and(eq(products.brandId, kora.id), inArray(products.name, names)));
  const have = new Set(existing.map((e) => e.name));
  const missing = DEMO_PRODUCTS.filter((p) => !have.has(p.name));
  if (missing.length) {
    await db.insert(products).values(
      missing.map(({ slug, ...p }) => ({
        ...p,
        brandId: kora.id,
        merchantUrl: `https://koraatelier.example/products/${slug}`,
        inStock: true,
      })),
    );
  }
  ensured = true;
}
