/**
 * Occasion Planner: occasion knowledge, the upcoming-festival calendar and look generation.
 *
 * Plans are generated either by the text model (gpt-oss) from a compact wardrobe + catalog slice,
 * or by a deterministic rules engine that maps the occasion to colours and garment slots.
 */
import { and, desc, eq, inArray, sql } from 'drizzle-orm';
import { db } from '../db/index.ts';
import { aiCredits, brands, occasionPlans, products, wardrobeItems } from '../db/schema.ts';
import { consumeAiCredit } from './aiService.ts';
import { generateJson } from './llmClient.ts';

// ==========================================
// COLOURS
// ==========================================

type Family =
  | 'red' | 'pink' | 'orange' | 'yellow' | 'gold' | 'green' | 'blue' | 'purple'
  | 'white' | 'black' | 'grey' | 'silver' | 'beige' | 'brown';

const FAMILY_WORDS: Array<[Family, string[]]> = [
  ['gold', ['gold', 'golden', 'zari', 'champagne', 'brass', 'kasavu']],
  ['silver', ['silver', 'metallic', 'chrome', 'pewter', 'mirror']],
  ['red', ['red', 'maroon', 'crimson', 'scarlet', 'wine', 'burgundy', 'ruby', 'vermilion', 'sindoor', 'oxblood', 'cherry']],
  ['pink', ['pink', 'rose', 'blush', 'fuchsia', 'magenta', 'rani', 'salmon']],
  ['orange', ['orange', 'saffron', 'rust', 'coral', 'peach', 'marigold', 'tangerine', 'terracotta', 'apricot']],
  ['yellow', ['yellow', 'mustard', 'turmeric', 'haldi', 'lemon', 'ochre', 'canary']],
  ['green', ['green', 'emerald', 'mint', 'sage', 'olive', 'parrot', 'bottle', 'teal', 'lime', 'henna', 'jade', 'pista']],
  ['blue', ['blue', 'navy', 'indigo', 'cobalt', 'sky', 'powder', 'denim', 'azure', 'midnight blue', 'peacock']],
  ['purple', ['purple', 'violet', 'lavender', 'lilac', 'plum', 'aubergine', 'mauve', 'orchid']],
  ['white', ['white', 'ivory', 'cream', 'pearl', 'off-white', 'ecru', 'chalk']],
  ['black', ['black', 'obsidian', 'jet', 'onyx', 'ink']],
  ['grey', ['grey', 'gray', 'slate', 'charcoal', 'ash', 'graphite', 'smoke']],
  ['beige', ['beige', 'sand', 'taupe', 'nude', 'camel', 'khaki', 'tan', 'stone', 'travertine', 'oat', 'biscuit']],
  ['brown', ['brown', 'chocolate', 'coffee', 'tobacco', 'cognac', 'walnut', 'mocha', 'chestnut']],
];

const FAMILY_HEX: Record<Family, string> = {
  red: '#C62828', pink: '#E0569B', orange: '#F08A24', yellow: '#F2C318', gold: '#C9A13B',
  green: '#2E8B57', blue: '#2F5BB7', purple: '#7B3FA0', white: '#F6F2E8', black: '#151515',
  grey: '#8A8F98', silver: '#C3C7CC', beige: '#D8C3A5', brown: '#6F4E37',
};

const NAMED_HEX: Record<string, string> = {
  'turmeric yellow': '#E8B10C', marigold: '#F2A20C', mustard: '#D4A017', 'leaf green': '#4C9A2A',
  mint: '#A8D5BA', ivory: '#F5F0E1', coral: '#F47C6A', 'henna green': '#5E7D2B', 'parrot green': '#3DAE2B',
  'rani pink': '#D6246E', peach: '#F6B99A', lime: '#B5D334', 'royal blue': '#2251C4', emerald: '#0E7C5A',
  fuchsia: '#C2187C', silver: '#C0C0C0', gold: '#C9A13B', 'antique gold': '#B08D3C', black: '#111111',
  wine: '#6B1E2E', maroon: '#7A1F2B', 'sindoor red': '#C1121F', 'deep red': '#A4161A', magenta: '#B5179E',
  'bottle green': '#1B4D3E', 'midnight blue': '#1C2541', navy: '#1F2A44', plum: '#5E2750',
  'pastel pink': '#F4C2C2', 'powder blue': '#B0C4DE', lavender: '#B9A6D9', champagne: '#E8D5B0',
  blush: '#E8B4B8', saffron: '#F28C28', white: '#FFFFFF', 'off-white': '#F3EEE3', cream: '#F2E6CC',
  'kasavu gold': '#CFA94A', orange: '#F57C00', yellow: '#F6C700', green: '#2E8B57', red: '#D32F2F',
  pink: '#E85D9A', purple: '#7B3FA0', teal: '#138086', grey: '#8A8A8A', charcoal: '#36454F',
  beige: '#D8C3A5', camel: '#C19A6B', tan: '#C8A27A', olive: '#6B7A3A', brown: '#6F4E37',
  'denim blue': '#3B5B8C', 'sky blue': '#87CEEB', rust: '#B7472A', terracotta: '#C8643B', indigo: '#3F3D99',
  burgundy: '#800020', 'forest green': '#228B22', 'sage green': '#9CAF88', 'dusty rose': '#C9A0A0',
  'pine green': '#01796F', 'cobalt blue': '#0047AB', 'peacock blue': '#00627A', 'india green': '#138808',
};

export function colorFamily(color: string): Family | null {
  const c = color.toLowerCase();
  let best: { fam: Family; len: number } | null = null;
  for (const [fam, words] of FAMILY_WORDS) {
    for (const w of words) {
      if (c.includes(w) && (!best || w.length > best.len)) best = { fam, len: w.length };
    }
  }
  return best?.fam ?? null;
}

export function swatch(name: string): { name: string; hex: string } {
  const key = name.trim().toLowerCase();
  if (NAMED_HEX[key]) return { name, hex: NAMED_HEX[key] };
  if (/^#[0-9a-f]{6}$/i.test(key)) return { name, hex: key };
  const fam = colorFamily(key);
  return { name, hex: fam ? FAMILY_HEX[fam] : '#A3A3A3' };
}

// ==========================================
// OCCASIONS
// ==========================================

export const ROLES = ['guest', 'family', 'bride', 'groom', 'host'] as const;
export type Role = (typeof ROLES)[number];

type Kind = 'ethnic' | 'onepiece' | 'top' | 'bottom' | 'layer' | 'shoes' | 'bag' | 'accessory';

/** [look name, womenswear description, menswear description, palette colour names, look tip] */
type LookTemplate = [string, string, string, string[], string];

interface OccasionDef {
  id: string;
  label: string;
  group: 'wedding' | 'festival' | 'everyday';
  description: string;
  palette: string[];
  dressCode: string;
  etiquette: string[];
  avoid: string[];
  /** Colour words guests usually avoid in their main outfit (not applied to the bride or groom). */
  avoidColorWords?: string[];
  /** Fabric or style words that do not suit the occasion (matched on item names and tags). */
  avoidMaterialWords?: string[];
  /** ethnic = Indian wear first; western = western first; either = mix across looks. */
  style: 'ethnic' | 'western' | 'either';
  extras: Kind[];
  accessories: string[];
  grooming: string;
  looks: LookTemplate[];
}

const ETHNIC_EXTRAS: Kind[] = ['shoes', 'accessory', 'bag', 'layer'];

const OCCASIONS: OccasionDef[] = [
  {
    id: 'haldi', label: 'Haldi', group: 'wedding',
    description: 'Daytime turmeric ceremony before the wedding; relaxed, joyful and messy.',
    palette: ['Turmeric Yellow', 'Marigold', 'Ivory', 'Leaf Green'],
    dressCode: 'Light cotton or mulmul in yellow and sunny shades: kurta sets, sharara or simple lehengas, kurta-pyjama for men.',
    etiquette: [
      'Turmeric paste stains, so wear something you do not mind getting marked.',
      'Many families coordinate in yellow; ask the hosts if there is a colour theme.',
      'Fresh flower jewellery is a popular, lightweight choice.',
    ],
    avoid: ['Heavy silk, velvet or delicate embroidery that turmeric will ruin', 'Expensive jewellery that can get stained or lost'],
    avoidMaterialWords: ['silk', 'velvet', 'kanjeevaram', 'kanjivaram', 'banarasi', 'zari', 'sequin', 'bridal', 'kundan', 'polki', 'diamond'],
    style: 'ethnic', extras: ['shoes', 'accessory'],
    accessories: ['Floral (gota or fresh-flower) jewellery', 'Kolhapuris or flat juttis', 'Small cotton potli'],
    grooming: 'Keep makeup minimal and waterproof; a loose braid or bun with flowers. Men: neat trim, skip heavy styling products.',
    looks: [
      ['Sunshine Mulmul', 'A yellow mulmul or cotton kurta with sharara or palazzo and a light printed dupatta.', 'A yellow or ivory cotton kurta with white pyjama and a printed stole.', ['Turmeric Yellow', 'Ivory'], 'Cotton dries fast if it gets splashed.'],
      ['Marigold Florals', 'A floral-print lehenga or anarkali in marigold and yellow tones, with flower jewellery.', 'An ivory kurta with a marigold or mustard Nehru jacket.', ['Marigold', 'Mustard', 'Ivory'], 'Pick prints: they hide turmeric marks better than plain fabric.'],
      ['Leafy Fresh', 'A mint or leaf-green kurta set with yellow accents for contrast.', 'A pastel-green kurta with ivory pyjama and kolhapuris.', ['Leaf Green', 'Turmeric Yellow', 'Ivory'], 'Green and yellow photograph beautifully in daylight.'],
    ],
  },
  {
    id: 'mehendi', label: 'Mehendi', group: 'wedding',
    description: 'Henna afternoon or evening with music; colourful, seated and playful.',
    palette: ['Henna Green', 'Parrot Green', 'Rani Pink', 'Marigold'],
    dressCode: 'Bright, playful ethnic wear: lehenga, sharara or gharara, flowy kurta sets; kurta with printed jacket for men.',
    etiquette: [
      'If you are getting henna, choose short or easy-to-roll sleeves and keep hands free while it dries.',
      'Guests often sit on floor seating or low cushions, so choose something comfortable.',
      'Green and bright colours are traditional but not mandatory.',
    ],
    avoid: ['Tight full sleeves if you are getting henna', 'Heavy embellishment that snags while sitting', 'Pale fabrics near wet henna'],
    style: 'ethnic', extras: ['shoes', 'accessory', 'bag'],
    accessories: ['Statement jhumkas or chandbalis', 'Flat juttis or mojaris', 'Potli bag', 'Stackable bangles (wear them after the henna dries)'],
    grooming: 'Hair up so it stays clear of wet henna; dewy, bright makeup. Men: tidy beard and a light ittar or perfume.',
    looks: [
      ['Classic Mehendi Green', 'A green lehenga or sharara with mirror or gota detailing and a contrast dupatta.', 'A green or mint kurta with an ivory churidar and a printed Nehru jacket.', ['Henna Green', 'Ivory', 'Gold'], 'Short sleeves make henna application easy.'],
      ['Rani & Marigold Brights', 'A rani-pink and marigold gharara set with tassel details.', 'A marigold or rust kurta with off-white pyjama.', ['Rani Pink', 'Marigold'], 'Colour-blocking stands out against green decor.'],
      ['Boho Prints', 'A printed tiered anarkali or kurta set with oxidised jewellery.', 'A block-printed kurta with linen trousers.', ['Parrot Green', 'Coral', 'Silver'], 'Prints and oxidised silver give a relaxed, playful look.'],
    ],
  },
  {
    id: 'sangeet', label: 'Sangeet', group: 'wedding',
    description: 'Music and dance night; glamorous, sparkly and made for movement.',
    palette: ['Royal Blue', 'Fuchsia', 'Emerald', 'Silver'],
    dressCode: 'Glam ethnic or Indo-western: sequinned lehengas, sarees, shararas, cape sets; bandhgala, embellished kurta or Indo-western jacket for men.',
    etiquette: [
      'Expect to dance: choose a skirt or trouser you can move freely in.',
      'Evening lighting loves shimmer, sequins and metallics.',
      'If you are performing, check whether the group is coordinating outfits.',
    ],
    avoid: ['Trailing hems or very heavy lehengas that make dancing hard', 'New, stiff shoes you have not broken in'],
    style: 'either', extras: ['shoes', 'accessory', 'bag', 'layer'],
    accessories: ['Statement earrings', 'Cushioned heels, block heels or embellished juttis', 'Embellished clutch', 'Cocktail ring'],
    grooming: 'Long-wear makeup with a shimmer eye; a sleek ponytail or soft waves stay put while dancing. Men: sharp fade or slicked-back hair.',
    looks: [
      ['Sequin Night', 'A sequinned lehenga or saree in royal blue or emerald with a statement blouse.', 'A velvet or embellished bandhgala in midnight blue with slim trousers.', ['Royal Blue', 'Silver'], 'Sequins catch stage lights: keep jewellery minimal.'],
      ['Indo-Western Edge', 'A cape or jacket set over a skirt or dhoti pants in fuchsia or metallic.', 'An asymmetric Indo-western kurta with a draped jacket.', ['Fuchsia', 'Champagne'], 'Dhoti pants and capes let you dance freely.'],
      ['Jewel-Tone Sharara', 'An emerald sharara set with mirror work and a sheer dupatta.', 'An emerald or bottle-green kurta with a silver-thread Nehru jacket.', ['Emerald', 'Silver'], 'Jewel tones look rich under warm evening light.'],
    ],
  },
  {
    id: 'wedding', label: 'Wedding ceremony', group: 'wedding',
    description: 'The main ceremony: traditional, rich and respectful of the rituals.',
    palette: ['Maroon', 'Emerald', 'Royal Blue', 'Antique Gold'],
    dressCode: 'Your finest traditional wear: silk sarees (Banarasi, Kanjeevaram), heavy lehengas or anarkalis; sherwani, achkan, bandhgala or silk kurta with dhoti for men.',
    etiquette: [
      'Many brides wear red, so guests commonly choose other rich colours.',
      'In many communities all-black or all-white is avoided at weddings; check with the hosts if unsure.',
      'Temples and gurdwaras may ask you to cover your head and shoulders and remove shoes; carry a dupatta or stole.',
      'Ceremonies can run long, so prioritise comfort under the finery.',
    ],
    avoid: ['Bridal red as a guest unless the hosts are fine with it', 'All-black or all-white outfits (in many communities)', 'Very revealing cuts at religious ceremonies'],
    avoidColorWords: ['red', 'scarlet', 'crimson', 'vermilion', 'sindoor', 'black', 'white'],
    style: 'ethnic', extras: ETHNIC_EXTRAS,
    accessories: ['Temple or kundan jewellery', 'Juttis, mojaris or comfortable heels', 'Potli or box clutch', 'Stole or dupatta for head covering'],
    grooming: 'Classic makeup with a defined eye and a bindi; a bun with gajra suits silk sarees. Men: fresh shave or neatly shaped beard; a safa or pagdi if the family is tying them.',
    looks: [
      ['Heritage Silk', 'A Kanjeevaram or Banarasi silk saree in emerald or royal blue with gold zari.', 'An ivory or gold silk sherwani with churidar and a contrast stole.', ['Emerald', 'Antique Gold'], 'Silk with zari is the timeless wedding choice.'],
      ['Regal Lehenga', 'A jewel-toned lehenga in wine or bottle green with a heavy dupatta.', 'A bandhgala or achkan in wine or midnight blue with matching trousers.', ['Wine', 'Bottle Green', 'Gold'], 'Deep shades read regal without clashing with bridal red.'],
      ['Graceful Anarkali', 'A floor-length anarkali in royal blue or teal with a zari dupatta.', 'A silk kurta with dhoti or churidar and an embroidered Nehru jacket.', ['Royal Blue', 'Gold'], 'Anarkalis are easy to sit and walk in through long rituals.'],
    ],
  },
  {
    id: 'reception', label: 'Reception', group: 'wedding',
    description: 'Evening celebration after the wedding; glamorous and often more western.',
    palette: ['Champagne', 'Midnight Blue', 'Blush', 'Silver'],
    dressCode: 'Evening glam: gowns, pre-draped or sequinned sarees, cocktail lehengas; tuxedo, suit or bandhgala for men.',
    etiquette: [
      'Receptions are usually less ritual-bound, so western and fusion wear is common.',
      'Darker colours are more widely accepted at receptions, though some families still prefer to avoid all-black.',
      'Expect photos with the couple on stage: pick something that sits well standing.',
    ],
    avoid: ['Out-dressing the couple with bridal-level heaviness', 'Ultra-casual fabrics like denim or cotton tees'],
    style: 'either', extras: ['shoes', 'bag', 'accessory', 'layer'],
    accessories: ['Diamond-look or pearl studs', 'Strappy heels or polished oxfords', 'Metallic clutch', 'Pocket square'],
    grooming: 'Polished evening makeup with a soft glam eye; a sleek bun or glossy waves. Men: clean, structured hairstyle and polished shoes.',
    looks: [
      ['Champagne Glam', 'A champagne or blush pre-draped saree gown with a sleek belt.', 'A champagne or ivory bandhgala with slim trousers.', ['Champagne', 'Blush'], 'Soft metallics glow under stage lights.'],
      ['Midnight Classic', 'A midnight-blue gown or saree with silver accents.', 'A midnight-blue tuxedo or suit with a crisp white shirt.', ['Midnight Blue', 'Silver'], 'Midnight blue is a richer alternative to black.'],
      ['Pastel Cocktail', 'A pastel cocktail lehenga or embellished gown in powder blue or lavender.', 'A pastel Indo-western jacket over a kurta.', ['Powder Blue', 'Lavender', 'Silver'], 'Pastels feel fresh at evening events.'],
    ],
  },
  {
    id: 'diwali', label: 'Diwali', group: 'festival',
    description: 'Festival of lights: new clothes, puja, family visits and card parties.',
    palette: ['Gold', 'Maroon', 'Marigold', 'Emerald'],
    dressCode: 'New festive ethnic wear: silk or chanderi sarees, kurta sets, lehengas; silk kurta with Nehru jacket for men.',
    etiquette: [
      'Wearing something new on Diwali is a widely followed tradition.',
      'Lakshmi Puja is usually in the evening; traditional wear suits the puja.',
      'Around diyas and firecrackers, keep loose dupattas pinned and prefer natural fabrics.',
    ],
    avoid: ['Flowy synthetic dupattas or sleeves near diyas and crackers', 'Very heavy outfits if you are hopping between homes'],
    style: 'ethnic', extras: ETHNIC_EXTRAS,
    accessories: ['Gold-tone or kundan jewellery', 'Juttis or kolhapuris', 'Potli bag', 'Bangles'],
    grooming: 'Warm, glowy makeup with a bold lip; a bun or braid keeps hair away from flames. Men: neat beard and a classic ittar.',
    looks: [
      ['Festive Gold', 'A silk saree in maroon or marigold with a gold border.', 'A gold or ivory silk kurta with a maroon Nehru jacket.', ['Gold', 'Maroon'], 'Gold glows beautifully in diya light.'],
      ['Card-Party Chic', 'An emerald kurta set or sharara with gota details.', 'An emerald kurta with ivory churidar.', ['Emerald', 'Gold'], 'Comfortable enough to sit through a long evening.'],
      ['Marigold Bright', 'A marigold or rani-pink lehenga or anarkali.', 'A marigold kurta with a printed jacket.', ['Marigold', 'Rani Pink'], 'Bright colours match the festive decor.'],
    ],
  },
  {
    id: 'navratri', label: 'Navratri / Garba', group: 'festival',
    description: 'Nine nights of Garba and Dandiya; colourful, twirl-ready and energetic.',
    palette: ['Red', 'Royal Blue', 'Yellow', 'Parrot Green'],
    dressCode: 'Chaniya choli with mirror work and a flared skirt; kediyu with dhoti or churidar for men. Many people follow a colour for each of the nine days.',
    etiquette: [
      'Colour-of-the-day: many people, especially in Maharashtra and Gujarat, wear a set colour each day. The sequence varies by year (it depends on the weekday Navratri begins), so check this year\'s list.',
      'You will dance for hours: choose breathable fabric and secure jewellery.',
      'Some devotees fast during Navratri; venues near temples may expect modest dressing.',
    ],
    avoid: ['Heavy, long dupattas that tangle while dancing', 'Slippery soles or new heels on dance floors'],
    style: 'ethnic', extras: ['shoes', 'accessory', 'bag'],
    accessories: ['Oxidised silver jewellery', 'Kamarbandh (waist belt)', 'Cushioned juttis or dance-friendly flats', 'Mirror-work potli'],
    grooming: 'Sweat-proof makeup and a high braid or bun; tikka and maang decorations add drama. Men: short, tidy hair and a sweat-proof sunscreen.',
    looks: [
      ['Mirror-Work Classic', 'A multicolour chaniya choli with mirror work and a cotton dupatta.', 'A mirror-work kediyu with a colourful dhoti.', ['Red', 'Yellow', 'Parrot Green'], 'Mirror work sparkles as you twirl.'],
      ['Colour-of-the-Day', 'A solid-colour chaniya choli matched to the day\'s colour with contrast borders.', 'A solid kurta in the day\'s colour with white churidar.', ['Royal Blue', 'Silver'], 'Plan the nine colours ahead and rotate pieces.'],
      ['Fusion Garba', 'A flared skirt with a crop top or short kurti and oxidised jewellery.', 'A short printed kurta with dhoti pants.', ['Orange', 'Royal Blue'], 'Separates let you mix and match across nights.'],
    ],
  },
  {
    id: 'eid', label: 'Eid', group: 'festival',
    description: 'Eid prayers, family visits and feasting; elegant, modest and new.',
    palette: ['White', 'Mint', 'Pastel Pink', 'Gold'],
    dressCode: 'New, modest festive wear: anarkali, sharara, salwar kameez or abaya; kurta pyjama or pathani suit for men, often white or pastel.',
    etiquette: [
      'Wearing new or your best clothes on Eid is a cherished tradition.',
      'For Eid prayers, choose modest clothes that cover shoulders and legs; women often cover their heads.',
      'A non-alcoholic attar (ittar) is a traditional finishing touch.',
    ],
    avoid: ['Very revealing cuts, especially when visiting the mosque or elders', 'Alcohol-based perfume if you are going to prayers (many prefer attar)'],
    style: 'ethnic', extras: ['shoes', 'accessory', 'bag'],
    accessories: ['Pearl or polki earrings', 'Juttis, mojaris or peshawari chappals', 'Embroidered potli', 'Attar'],
    grooming: 'Soft, fresh makeup and kohl; a neatly pinned dupatta or hijab. Men: groomed beard, kohl optional, attar on the wrists.',
    looks: [
      ['Pastel Grace', 'A pastel anarkali or sharara in mint or blush with chikankari work.', 'A crisp white or pastel kurta pyjama with a chikankari finish.', ['Mint', 'White'], 'Chikankari is light and elegant in daytime.'],
      ['Festive Jewel', 'An emerald or royal-blue silk suit with a gold-edged dupatta.', 'A pathani suit in bottle green or navy.', ['Emerald', 'Gold'], 'Rich tones carry well into evening dawats.'],
      ['Ivory & Gold', 'An ivory kurta set or abaya with gold embroidery.', 'An ivory kurta with a gold-thread Nehru jacket.', ['Ivory', 'Gold'], 'Ivory and gold feels festive yet modest.'],
    ],
  },
  {
    id: 'holi', label: 'Holi', group: 'festival',
    description: 'Festival of colours: outdoor, playful and very messy.',
    palette: ['White', 'Rani Pink', 'Yellow', 'Green'],
    dressCode: 'Old or inexpensive white or light cotton clothes you can throw away, with full sleeves for skin protection.',
    etiquette: [
      'White is the traditional canvas: colours show up brightly on it.',
      'Oil your hair and skin (coconut oil works) before playing so colour washes off easily.',
      'Always ask before applying colour to someone, and be gentle around elders and children.',
    ],
    avoid: ['New or expensive clothes and shoes', 'Contact lenses and valuable jewellery', 'Synthetic fabrics that trap heat'],
    avoidMaterialWords: ['silk', 'velvet', 'sequin', 'kanjeevaram', 'banarasi', 'zari', 'bridal', 'leather', 'suede', 'cashmere', 'kundan', 'polki', 'diamond'],
    style: 'western', extras: ['shoes', 'accessory'],
    accessories: ['Sunglasses to protect your eyes', 'Old flip-flops or washable sneakers', 'A bandana or scarf for your hair', 'Waterproof phone pouch'],
    grooming: 'Oil hair and skin first; braid or tie hair up; skip makeup apart from sunscreen and a lip balm. Men: oil hair and beard.',
    looks: [
      ['Classic White Canvas', 'An old white cotton kurta with leggings or a white tee with joggers.', 'An old white kurta-pyjama or a white tee with track pants.', ['White', 'Rani Pink'], 'Full sleeves protect your skin from strong colours.'],
      ['Comfy Cotton', 'A loose cotton shirt with cotton trousers you can toss later.', 'A light cotton shirt and shorts or pyjamas.', ['White', 'Yellow'], 'Cotton is breathable during hours outdoors.'],
      ['Tie-Dye Play', 'A tie-dye or printed tee with denim shorts or joggers.', 'A printed tee with old denim.', ['Rani Pink', 'Green', 'Yellow'], 'Prints hide stains if you want to wear them again.'],
    ],
  },
  {
    id: 'durga-puja', label: 'Durga Puja', group: 'festival',
    description: 'Pandal hopping, anjali and adda over several days; Bengali traditional wear shines.',
    palette: ['Deep Red', 'White', 'Gold', 'Saffron'],
    dressCode: 'Traditional Bengali wear: tant, Dhakai or garad sarees; dhoti-panjabi or kurta-pyjama for men.',
    etiquette: [
      'Many people wear something new on each day of the Pujo.',
      'Red-and-white sarees (laal paar sada) are iconic, especially for sindoor khela on Bijoya Dashami, traditionally by married women.',
      'Pandal hopping means crowds and lots of walking: wear comfortable footwear.',
    ],
    avoid: ['Uncomfortable heels for pandal hopping', 'Heavy synthetics in humid weather'],
    style: 'ethnic', extras: ['shoes', 'accessory', 'bag'],
    accessories: ['Shankha-pola or red-and-white bangles', 'Big red bindi', 'Comfortable flats or kolhapuris', 'Cloth jhola bag'],
    grooming: 'Kohl-lined eyes, a red bindi and a low bun with flowers. Men: neat side parting, sandalwood fragrance.',
    looks: [
      ['Laal Paar Sada', 'A white or off-white saree with a red border (laal paar sada).', 'A white dhoti with a red or cream panjabi.', ['White', 'Deep Red'], 'The red-and-white combination is the classic Pujo look.'],
      ['Ashtami Silk', 'A garad or Benarasi silk saree with gold motifs for Ashtami anjali.', 'A silk panjabi in saffron or gold with a white pyjama.', ['Saffron', 'Gold'], 'Silk suits the morning anjali.'],
      ['Pandal-Hop Easy', 'A tant cotton saree or cotton kurta set in a bright shade.', 'A cotton panjabi with churidar and comfortable sandals.', ['Saffron', 'White'], 'Cotton keeps you cool in crowded pandals.'],
    ],
  },
  {
    id: 'onam', label: 'Onam', group: 'festival',
    description: 'Kerala\'s harvest festival: pookalam, Onasadya and the classic kasavu.',
    palette: ['Off-white', 'Kasavu Gold', 'Leaf Green', 'Marigold'],
    dressCode: 'Kasavu (off-white with gold border): set mundu or kasavu saree, pattu pavada for girls; mundu with a shirt or jubba for men.',
    etiquette: [
      'Off-white with a gold border is the iconic Onam look; colour accents come through the blouse or shirt.',
      'Onasadya is traditionally eaten seated on a banana leaf, so choose something easy to sit in.',
      'Jasmine in the hair is a classic touch.',
    ],
    avoid: ['Heavy, stiff fabrics in the warm, humid weather', 'Very loud prints that clash with the kasavu tradition'],
    style: 'ethnic', extras: ['shoes', 'accessory'],
    accessories: ['Temple jewellery or gold-tone jhumkas', 'Jasmine gajra', 'Simple flat sandals'],
    grooming: 'Kohl-rimmed eyes, a small bindi and jasmine in a braid or bun. Men: neatly combed hair, sandal paste optional.',
    looks: [
      ['Classic Kasavu', 'A kasavu saree with a gold border and a gold or green blouse.', 'A kasavu mundu with a crisp off-white shirt.', ['Off-white', 'Kasavu Gold'], 'The kasavu border is the heart of the look.'],
      ['Set Mundu Modern', 'A set mundu with a contrast leaf-green or marigold blouse.', 'A kasavu mundu with a pastel kurta or jubba.', ['Off-white', 'Leaf Green'], 'A contrast blouse modernises the classic.'],
      ['Kasavu Fusion', 'A kasavu-border kurta or skirt set with temple jewellery.', 'A kasavu-border shirt with a mundu.', ['Kasavu Gold', 'Marigold'], 'Fusion pieces work for office Onam celebrations.'],
    ],
  },
  {
    id: 'pongal', label: 'Pongal / Sankranti', group: 'festival',
    description: 'Harvest festival in mid-January: kolam, sugarcane and traditional silks.',
    palette: ['Turmeric Yellow', 'Leaf Green', 'Maroon', 'Gold'],
    dressCode: 'Traditional South Indian wear: silk or cotton sarees, pavadai/half-saree; veshti with a shirt for men. Kite-flying regions favour comfortable kurtas.',
    etiquette: [
      'New clothes are customary for the festival.',
      'Morning rituals and kolam drawing are outdoors, so cotton silks are practical.',
      'Yellow and green echo turmeric and sugarcane, both part of the celebration.',
    ],
    avoid: ['Fussy western wear for family rituals', 'Heavy fabrics in the daytime sun'],
    style: 'ethnic', extras: ['shoes', 'accessory'],
    accessories: ['Temple jewellery', 'Jasmine flowers', 'Simple chappals or kolhapuris'],
    grooming: 'Braided hair with jasmine, kohl and a bindi. Men: vibhuti or tilak if part of your family\'s tradition, neat hair.',
    looks: [
      ['Silk Tradition', 'A silk saree in yellow or green with a contrast maroon border.', 'A white veshti with a silk shirt in yellow or green.', ['Turmeric Yellow', 'Maroon'], 'A contrast border keeps silk sarees classic.'],
      ['Half-Saree Charm', 'A half-saree (pavadai davani) in green and gold.', 'A veshti with a cream kurta and angavastram.', ['Leaf Green', 'Gold'], 'Gold accents look festive without being heavy.'],
      ['Cotton Comfort', 'A cotton saree or kurta set in turmeric yellow.', 'A cotton kurta with veshti or pyjama.', ['Turmeric Yellow', 'Off-white'], 'Cotton is easier for outdoor kolam and cooking.'],
    ],
  },
  {
    id: 'raksha-bandhan', label: 'Raksha Bandhan', group: 'festival',
    description: 'Daytime family ritual between siblings; light, cheerful festive wear.',
    palette: ['Peach', 'Mint', 'Yellow', 'Coral'],
    dressCode: 'Light festive ethnic: cotton or chanderi kurta sets, light sarees; kurta with churidar or jeans for men.',
    etiquette: [
      'It is a family daytime ritual, so comfortable, light festive wear works best.',
      'Pastels and brights are both common; there is no set colour.',
      'Covering your head with a dupatta during the puja is customary in some families.',
    ],
    avoid: ['Heavy party wear for a daytime family event'],
    style: 'ethnic', extras: ['shoes', 'accessory'],
    accessories: ['Light jhumkas', 'Juttis or sandals', 'Bangles'],
    grooming: 'Fresh, light makeup and open waves or a braid. Men: clean shave or neat stubble.',
    looks: [
      ['Pastel Day', 'A peach or mint chanderi kurta set with a light dupatta.', 'A mint or peach cotton kurta with white churidar.', ['Peach', 'Mint'], 'Pastels feel fresh for a daytime ritual.'],
      ['Sunny Sibling', 'A yellow cotton kurta with palazzos.', 'A yellow kurta with jeans and loafers.', ['Yellow', 'Off-white'], 'Kurta-with-jeans is relaxed and photo-friendly.'],
      ['Coral Festive', 'A coral anarkali or light saree with gota details.', 'A coral or rust kurta with an ivory Nehru jacket.', ['Coral', 'Ivory'], 'Coral flatters most skin tones in daylight.'],
    ],
  },
  {
    id: 'karva-chauth', label: 'Karva Chauth', group: 'festival',
    description: 'Evening of fasting, puja and moonrise; traditionally bridal-inspired for married women.',
    palette: ['Sindoor Red', 'Maroon', 'Rani Pink', 'Gold'],
    dressCode: 'Bridal-inspired ethnic wear for women observing the fast: red, maroon or pink sarees and lehengas; kurta sets for men joining the puja.',
    etiquette: [
      'Red and other bridal colours are traditional for married women observing the fast.',
      'Mehendi, bangles and sindoor are commonly part of the look.',
      'You are fasting all day, so choose light, comfortable fabric under the finery.',
    ],
    avoid: ['Black and white (traditionally avoided by many observing the fast)', 'Tight, heavy outfits while fasting'],
    avoidColorWords: ['black', 'white'],
    style: 'ethnic', extras: ['shoes', 'accessory', 'bag'],
    accessories: ['Glass or lac bangles', 'Maang tikka', 'Sindoor and bindi', 'Embroidered juttis'],
    grooming: 'Bridal-inspired makeup with a bold red lip and mehendi on the hands. Men: neat beard and a festive kurta.',
    looks: [
      ['Bridal Red', 'A red Banarasi saree or lehenga with gold jewellery.', 'A maroon or gold kurta with an ivory churidar.', ['Sindoor Red', 'Gold'], 'Your wedding lehenga or saree is a lovely rewear.'],
      ['Rani Romance', 'A rani-pink anarkali with gota-patti work.', 'A rani or wine kurta with a printed jacket.', ['Rani Pink', 'Gold'], 'Pink is a softer take on the bridal palette.'],
      ['Maroon Elegance', 'A maroon silk suit with a zari dupatta.', 'A maroon kurta with a gold Nehru jacket.', ['Maroon', 'Antique Gold'], 'Maroon and gold look rich under evening light.'],
    ],
  },
  {
    id: 'christmas', label: 'Christmas', group: 'festival',
    description: 'Midnight mass, family lunch and parties; festive reds, greens and sparkle.',
    palette: ['Red', 'Bottle Green', 'Gold', 'White'],
    dressCode: 'Smart and festive: dresses, knits and tailored trousers; shirts, sweaters or blazers for men. Neat and modest for church services.',
    etiquette: [
      'For midnight mass, neat, modest clothes and covered shoulders are a respectful choice.',
      'Red, green and gold are traditional; velvet and knits suit winter evenings.',
      'North Indian winters are cold at night: layer up.',
    ],
    avoid: ['Very revealing outfits for church', 'Underestimating winter evenings in North India'],
    style: 'western', extras: ['shoes', 'layer', 'bag', 'accessory'],
    accessories: ['Pearl or gold studs', 'Ankle boots or loafers', 'Velvet or metallic clutch', 'Wool scarf'],
    grooming: 'A classic red lip and soft curls. Men: neat hair and a warm, woody fragrance.',
    looks: [
      ['Velvet Red', 'A red velvet or satin midi dress with gold accessories.', 'A deep-red knit or shirt with navy trousers and loafers.', ['Red', 'Gold'], 'Velvet feels luxurious and warm.'],
      ['Evergreen', 'A bottle-green knit dress or co-ord set with boots.', 'A bottle-green sweater over a white shirt with chinos.', ['Bottle Green', 'White'], 'Green is festive without being literal.'],
      ['Winter White & Gold', 'A cream knit with a gold skirt or tailored trousers.', 'A cream sweater with a camel blazer.', ['Cream', 'Gold', 'Camel'], 'Winter whites look crisp in photos.'],
    ],
  },
  {
    id: 'new-year', label: 'New Year\'s Eve', group: 'festival',
    description: 'Countdown parties, house parties or a night out; maximum sparkle.',
    palette: ['Black', 'Silver', 'Gold', 'Midnight Blue'],
    dressCode: 'Party glam: sequins, satin, metallics and sharp tailoring; suits, blazers or dark shirts for men.',
    etiquette: [
      'Check the venue: rooftops and outdoor parties in North India get cold after midnight.',
      'Clubs and hotels may enforce a dress code (closed shoes for men, no shorts).',
    ],
    avoid: ['Uncomfortable heels for a long night', 'Skipping a layer for outdoor venues'],
    style: 'western', extras: ['shoes', 'layer', 'bag', 'accessory'],
    accessories: ['Statement earrings', 'Metallic clutch', 'Block heels or polished boots', 'Watch'],
    grooming: 'Glitter or metallic eyeliner, glossy lips; slicked or voluminous hair. Men: sharp haircut and a fresh fragrance.',
    looks: [
      ['Sequin Countdown', 'A silver or gold sequin dress with a faux-fur or tailored jacket.', 'A black shirt with a velvet blazer and slim trousers.', ['Silver', 'Black'], 'Sequins plus one bold accessory is enough.'],
      ['Midnight Satin', 'A midnight-blue satin slip or co-ord set.', 'A midnight-blue suit with a black tee.', ['Midnight Blue', 'Silver'], 'Satin catches party lights subtly.'],
      ['All-Black Sharp', 'A black jumpsuit or tuxedo dress with gold jewellery.', 'An all-black look: black shirt, trousers and boots.', ['Black', 'Gold'], 'Gold accents keep all-black festive.'],
    ],
  },
  {
    id: 'national-day', label: 'Republic / Independence Day', group: 'festival',
    description: 'Flag hoisting, school and office events; simple, crisp and patriotic.',
    palette: ['Saffron', 'White', 'India Green', 'Navy'],
    dressCode: 'Crisp whites or khadi; tricolour-inspired accents in saffron and green.',
    etiquette: [
      'Tricolour-inspired colours are a popular way to celebrate.',
      'Do not wear the national flag itself as a costume or below the waist; the Flag Code of India restricts this.',
      'Khadi and handloom are a meaningful nod to the freedom movement.',
    ],
    avoid: ['Using the actual national flag as clothing', 'Overly flashy party wear for a flag-hoisting ceremony'],
    style: 'ethnic', extras: ['shoes', 'accessory'],
    accessories: ['A tricolour-inspired dupatta or stole', 'Kolhapuris or loafers', 'Simple silver jewellery'],
    grooming: 'Fresh, natural makeup. Men: neat and clean-shaven or trimmed.',
    looks: [
      ['Khadi White', 'A white khadi kurta with a saffron-and-green dupatta.', 'A white khadi kurta with a Nehru jacket.', ['White', 'Saffron', 'India Green'], 'Khadi is light, crisp and meaningful.'],
      ['Saffron Accent', 'A saffron kurta with white palazzos.', 'A saffron kurta with white pyjama.', ['Saffron', 'White'], 'One saffron piece is enough for the theme.'],
      ['Handloom Office', 'A handloom saree in white and green for office celebrations.', 'A white shirt with navy trousers and a green pocket square.', ['White', 'India Green', 'Navy'], 'Works for office flag hoisting.'],
    ],
  },
  {
    id: 'office', label: 'Office', group: 'everyday',
    description: 'Workdays, presentations and client meetings.',
    palette: ['Navy', 'White', 'Beige', 'Charcoal'],
    dressCode: 'Business casual: shirts, tailored trousers, cotton kurtas, handloom sarees; blazers for meetings.',
    etiquette: [
      'Follow your company\'s dress code; client meetings usually call for one notch more formal.',
      'Indian business wear (kurta, saree, bandhgala) is entirely office-appropriate.',
    ],
    avoid: ['Loud logos and distressed denim on meeting days', 'Uncomfortable shoes for a long commute'],
    style: 'western', extras: ['shoes', 'layer', 'bag', 'accessory'],
    accessories: ['Minimal watch', 'Structured tote or laptop bag', 'Loafers, block heels or oxfords', 'Small studs'],
    grooming: 'Natural makeup and a neat low bun or blow-dry. Men: tidy haircut, trimmed beard.',
    looks: [
      ['Boardroom Classic', 'A crisp shirt with tailored trousers and a blazer.', 'A white shirt with navy trousers and a charcoal blazer.', ['Navy', 'White', 'Charcoal'], 'A blazer instantly levels up for meetings.'],
      ['Indian Business', 'A handloom cotton saree or straight kurta with cigarette pants.', 'A linen kurta with trousers or a bandhgala for formal days.', ['Beige', 'Indigo'], 'Linen and cotton stay fresh in the heat.'],
      ['Smart Casual Friday', 'A knit top with wide-leg trousers.', 'A polo or casual shirt with chinos.', ['Beige', 'Navy'], 'Keep one structured piece to stay polished.'],
    ],
  },
  {
    id: 'date', label: 'Date night', group: 'everyday',
    description: 'Dinner, drinks or a movie; relaxed but considered.',
    palette: ['Wine', 'Black', 'Blush', 'Gold'],
    dressCode: 'Smart casual to dressy depending on the venue: slip or wrap dresses, co-ords, well-fitted shirts and dark denim.',
    etiquette: [
      'Match the venue: a rooftop bar calls for more polish than a cafe.',
      'Comfort reads as confidence, so wear something you have tested.',
    ],
    avoid: ['Brand-new shoes you have not broken in', 'Overpowering perfume'],
    style: 'western', extras: ['shoes', 'bag', 'accessory', 'layer'],
    accessories: ['Delicate gold jewellery', 'Mini bag', 'Strappy sandals or clean sneakers', 'Watch'],
    grooming: 'Soft glam makeup and loose waves. Men: fresh haircut, light fragrance.',
    looks: [
      ['Wine Evening', 'A wine wrap or slip dress with gold jewellery.', 'A wine or black shirt with dark jeans and Chelsea boots.', ['Wine', 'Gold'], 'Deep wine is romantic and flattering.'],
      ['Easy Chic', 'A blush top with tailored trousers and mules.', 'A linen shirt with chinos and loafers.', ['Blush', 'Beige'], 'Effortless works for cafes and walks.'],
      ['Little Black Look', 'A black midi dress or co-ord with a statement earring.', 'A black tee with a blazer and dark denim.', ['Black', 'Gold'], 'Black is the no-fail evening base.'],
    ],
  },
  {
    id: 'travel', label: 'Travel', group: 'everyday',
    description: 'Flights, road trips and sightseeing; comfortable and layered.',
    palette: ['Beige', 'Olive', 'Denim Blue', 'White'],
    dressCode: 'Comfortable layers: breathable tees, relaxed trousers, a light jacket and walking shoes.',
    etiquette: [
      'Carry a stole or scarf for temples, mosques or gurdwaras that ask you to cover your head or shoulders.',
      'Check the destination\'s weather: hill stations can be cold even in summer evenings.',
    ],
    avoid: ['Heavy luggage of single-use outfits', 'New shoes for long walking days'],
    style: 'western', extras: ['shoes', 'layer', 'bag', 'accessory'],
    accessories: ['Crossbody bag', 'Walking sneakers', 'Sunglasses', 'Light stole or scarf'],
    grooming: 'SPF and a tinted balm; low-maintenance braids or a cap. Men: travel-size grooming kit.',
    looks: [
      ['Airport Easy', 'A knit co-ord or relaxed tee with joggers and a light jacket.', 'A tee with joggers or chinos and a light jacket.', ['Beige', 'White'], 'Layers handle cold planes and warm arrivals.'],
      ['Sightseeing Day', 'A cotton shirt with wide-leg trousers and sneakers.', 'A linen shirt with shorts or chinos.', ['Olive', 'White'], 'Neutral bases mix and match across days.'],
      ['Denim Days', 'A denim shirt or jacket over a white tee with trousers.', 'A denim jacket with a white tee and chinos.', ['Denim Blue', 'White'], 'One denim layer goes with everything.'],
    ],
  },
  {
    id: 'party', label: 'Party', group: 'everyday',
    description: 'Birthdays, house parties and cocktail evenings.',
    palette: ['Black', 'Emerald', 'Fuchsia', 'Silver'],
    dressCode: 'Party-ready: dresses, co-ords, satin and sequins; printed shirts or blazers for men.',
    etiquette: [
      'Check the theme or dress code on the invite.',
      'For house parties, smart casual usually hits the mark.',
    ],
    avoid: ['Out-dressing the host at a casual house party', 'Uncomfortable heels for standing events'],
    style: 'western', extras: ['shoes', 'bag', 'accessory', 'layer'],
    accessories: ['Statement earrings', 'Mini bag', 'Block heels or clean sneakers', 'Rings'],
    grooming: 'A bold eye or bold lip (pick one); textured hair. Men: textured crop, fresh fragrance.',
    looks: [
      ['Satin Pop', 'An emerald or fuchsia satin dress or co-ord.', 'A satin or printed shirt with black trousers.', ['Emerald', 'Black'], 'One bold colour carries the whole look.'],
      ['Sparkle Lite', 'A sequin top with black trousers.', 'A black tee under a textured blazer.', ['Silver', 'Black'], 'Sparkle on one piece keeps it wearable.'],
      ['Fuchsia Statement', 'A fuchsia mini or midi dress with silver accents.', 'A fuchsia or wine shirt with dark denim.', ['Fuchsia', 'Silver'], 'Bright colour photographs well at night.'],
    ],
  },
  {
    id: 'other', label: 'Something else', group: 'everyday',
    description: 'Any other occasion; tell us more in your notes.',
    palette: ['Navy', 'Ivory', 'Emerald', 'Gold'],
    dressCode: 'Smart and versatile pieces that can go dressier or more relaxed.',
    etiquette: ['When unsure, dress one notch above what you expect and ask the host.'],
    avoid: ['Untested new shoes on the day'],
    style: 'either', extras: ['shoes', 'bag', 'accessory', 'layer'],
    accessories: ['Classic watch or studs', 'Versatile bag', 'Comfortable polished shoes'],
    grooming: 'Polished and simple: neat hair and natural makeup.',
    looks: [
      ['Versatile Classic', 'A navy dress or kurta set with gold accents.', 'A navy shirt with beige trousers.', ['Navy', 'Gold'], 'Navy is the safest smart colour.'],
      ['Ivory Ease', 'An ivory kurta or blouse with tailored trousers.', 'An ivory kurta or shirt with chinos.', ['Ivory', 'Beige'], 'Light neutrals feel fresh by day.'],
      ['Jewel Accent', 'An emerald piece with neutral basics.', 'An emerald shirt or kurta with neutral trousers.', ['Emerald', 'Ivory'], 'One jewel tone lifts a simple outfit.'],
    ],
  },
];

const OCCASION_BY_ID = new Map(OCCASIONS.map((o) => [o.id, o]));
export const OCCASION_IDS = OCCASIONS.map((o) => o.id);

export function getOccasion(id: string): OccasionDef | undefined {
  return OCCASION_BY_ID.get(id);
}

// ==========================================
// FESTIVAL CALENDAR
// ==========================================

interface FestivalSeed {
  id: string;
  name: string;
  occasion: string;
  /** Exact date (fixed-date festivals only). */
  date?: string;
  /** Approximate month (YYYY-MM) for lunar or regional calendars. */
  month?: string;
  monthLabel?: string;
  note?: string;
}

const FIXED_ANNUAL: Array<{ id: string; name: string; occasion: string; md: string; note?: string }> = [
  { id: 'new-years-eve', name: 'New Year\'s Eve', occasion: 'new-year', md: '12-31' },
  { id: 'republic-day', name: 'Republic Day', occasion: 'national-day', md: '01-26' },
  { id: 'independence-day', name: 'Independence Day', occasion: 'national-day', md: '08-15' },
  { id: 'christmas', name: 'Christmas', occasion: 'christmas', md: '12-25' },
];

const APPROX_NOTE = 'Date follows the lunar or regional calendar; check your local calendar.';

/** Lunar / regional festivals: month only, never an invented exact date. */
const APPROX_FESTIVALS: FestivalSeed[] = [
  { id: 'pongal-2027', name: 'Pongal / Makar Sankranti', occasion: 'pongal', month: '2027-01', monthLabel: 'Mid-Jan 2027' },
  { id: 'eid-ul-fitr-2027', name: 'Eid al-Fitr', occasion: 'eid', month: '2027-03', monthLabel: 'Mar 2027', note: 'Depends on the moon sighting; check your local calendar.' },
  { id: 'holi-2027', name: 'Holi', occasion: 'holi', month: '2027-03', monthLabel: 'Mar 2027' },
  { id: 'eid-ul-adha-2027', name: 'Eid al-Adha', occasion: 'eid', month: '2027-05', monthLabel: 'May 2027', note: 'Depends on the moon sighting; check your local calendar.' },
  { id: 'raksha-bandhan-2027', name: 'Raksha Bandhan', occasion: 'raksha-bandhan', month: '2027-08', monthLabel: 'Aug 2027' },
  { id: 'onam-2027', name: 'Onam', occasion: 'onam', month: '2027-08', monthLabel: 'Aug–Sep 2027' },
  { id: 'navratri-2027', name: 'Navratri', occasion: 'navratri', month: '2027-09', monthLabel: 'Sep–Oct 2027', note: 'Nine nights; the colour-of-the-day sequence changes every year. Check your local calendar.' },
  { id: 'durga-puja-2027', name: 'Durga Puja', occasion: 'durga-puja', month: '2027-10', monthLabel: 'Oct 2027' },
  { id: 'karva-chauth-2027', name: 'Karva Chauth', occasion: 'karva-chauth', month: '2027-10', monthLabel: 'Oct 2027' },
  { id: 'diwali-2027', name: 'Diwali', occasion: 'diwali', month: '2027-10', monthLabel: 'Oct–Nov 2027' },
];

export function todayIso(now = new Date()): string {
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

function addDays(iso: string, days: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

export function daysBetween(fromIso: string, toIso: string): number {
  return Math.round((Date.parse(`${toIso}T00:00:00Z`) - Date.parse(`${fromIso}T00:00:00Z`)) / 86_400_000);
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export interface UpcomingFestival {
  id: string;
  name: string;
  occasion: string;
  date: string | null;
  month: string;
  monthLabel: string;
  dateApprox: boolean;
  daysAway: number | null;
  note: string;
}

export function upcomingFestivals(now = new Date()): UpcomingFestival[] {
  const today = todayIso(now);
  const end = addDays(today, 365);
  const thisMonth = today.slice(0, 7);
  const out: UpcomingFestival[] = [];
  const year = now.getFullYear();
  for (const y of [year, year + 1]) {
    for (const f of FIXED_ANNUAL) {
      const date = `${y}-${f.md}`;
      if (date < today || date > end) continue;
      out.push({
        id: `${f.id}-${y}`, name: f.name, occasion: f.occasion, date, month: date.slice(0, 7),
        monthLabel: `${Number(f.md.slice(3))} ${MONTHS[Number(f.md.slice(0, 2)) - 1]} ${y}`,
        dateApprox: false, daysAway: daysBetween(today, date), note: f.note ?? '',
      });
    }
  }
  for (const f of APPROX_FESTIVALS) {
    const month = f.month!;
    if (month < thisMonth || `${month}-01` > end) continue;
    out.push({
      id: f.id, name: f.name, occasion: f.occasion, date: null, month,
      monthLabel: f.monthLabel ?? `${MONTHS[Number(month.slice(5)) - 1]} ${month.slice(0, 4)}`,
      dateApprox: true, daysAway: null, note: f.note ?? APPROX_NOTE,
    });
  }
  out.sort((a, b) => (a.date ?? `${a.month}-15`).localeCompare(b.date ?? `${b.month}-15`));
  return out;
}

export function catalog(now = new Date()) {
  return {
    today: todayIso(now),
    roles: ROLES,
    maxBudgetInr: MAX_BUDGET,
    occasions: OCCASIONS.map((o) => ({
      id: o.id,
      label: o.label,
      group: o.group,
      description: o.description,
      palette: o.palette.map(swatch),
      dressCode: o.dressCode,
      etiquette: o.etiquette,
      avoid: o.avoid,
    })),
    festivals: upcomingFestivals(now),
  };
}

export const MAX_BUDGET = 1_000_000;

// ==========================================
// PLAN GENERATION
// ==========================================

export interface PlanLook {
  name: string;
  description: string;
  palette: string[];
  wardrobeItemIds: number[];
  productIds: number[];
  accessories: string[];
  hairAndGrooming: string;
  tips: string[];
  shoppingTotalInr: number;
}

export interface GeneratedPlan {
  generatedAt: string;
  source: 'ai' | 'rules';
  looks: PlanLook[];
  avoid: string[];
  shoppingTotalInr: number;
}

type PlanRow = typeof occasionPlans.$inferSelect;
type WardrobeRow = Pick<typeof wardrobeItems.$inferSelect, 'id' | 'name' | 'category' | 'color' | 'imageUrl' | 'tags' | 'isFavorite' | 'isAvailable'>;
interface CatalogProduct {
  id: number;
  name: string;
  category: string;
  colors: string[];
  priceInr: number;
  discountPct: number;
  finalPriceInr: number;
  brandName: string;
}

type Gender = 'women' | 'men' | 'all';

const ETHNIC_WORDS = ['kurta', 'kurti', 'saree', 'sari', 'lehenga', 'sherwani', 'anarkali', 'sharara', 'gharara', 'dhoti', 'bandhgala', 'nehru', 'salwar', 'churidar', 'choli', 'mundu', 'kasavu', 'veshti', 'banarasi', 'kanjeevaram', 'kanjivaram', 'zari', 'chikankari', 'achkan', 'pathani', 'kediyu', 'panjabi', 'ethnic', 'jodhpuri', 'pavadai'];
const WOMEN_ONLY = ['jhumka', 'earring', 'bangle', 'potli', 'clutch', 'top-handle', 'handbag', 'saree', 'sari', 'lehenga', 'anarkali', 'sharara', 'gharara', 'choli', 'blouse', 'dress', 'skirt', 'gown', 'kurti', 'pavadai', 'heels'];
const MEN_ONLY = ['sherwani', 'dhoti', 'bandhgala', 'achkan', 'pathani', 'kediyu', 'mundu', 'veshti', 'tuxedo', 'panjabi'];

function kindOf(category: string, name: string): Kind {
  const c = category.toLowerCase();
  const n = name.toLowerCase();
  if (c.includes('ethnic') || ETHNIC_WORDS.some((w) => c.includes(w))) return 'ethnic';
  if (/dress|gown|jumpsuit/.test(c)) return 'onepiece';
  if (/jacket|coat|blazer|shrug|cardigan|outer/.test(c)) return ETHNIC_WORDS.some((w) => n.includes(w)) ? 'ethnic' : 'layer';
  if (/shoe|footwear|sneaker|heel|boot|sandal|jutti|mojari|loafer/.test(c)) return 'shoes';
  if (/bag|clutch|potli|tote/.test(c)) return 'bag';
  if (/access|jewel|watch|scarf|stole|belt|earring|sunglass/.test(c)) return 'accessory';
  if (/jean|trouser|skirt|short|pant|bottom|legging|palazzo/.test(c)) return 'bottom';
  if (/shirt|tee|top|blouse|sweater|knit|polo|hoodie/.test(c)) return 'top';
  // Unknown category: guess from the name.
  if (ETHNIC_WORDS.some((w) => n.includes(w))) return 'ethnic';
  if (/dress|gown|jumpsuit/.test(n)) return 'onepiece';
  if (/jacket|coat|blazer/.test(n)) return 'layer';
  if (/bag|clutch|potli/.test(n)) return 'bag';
  if (/shoe|sneaker|heel|boot|jutti|loafer/.test(n)) return 'shoes';
  if (/jean|trouser|skirt|pant/.test(n)) return 'bottom';
  if (/shirt|tee|top/.test(n)) return 'top';
  return 'accessory';
}

function genderFits(gender: Gender, text: string): boolean {
  const t = text.toLowerCase();
  if (gender === 'men') return !WOMEN_ONLY.some((w) => t.includes(w));
  if (gender === 'women') return !MEN_ONLY.some((w) => t.includes(w));
  return true;
}

function genderFor(role: string, genderPreference: string): Gender {
  if (role === 'bride') return 'women';
  if (role === 'groom') return 'men';
  const g = genderPreference.toLowerCase();
  if (g.startsWith('women')) return 'women';
  if (g.startsWith('men')) return 'men';
  return 'all';
}

function finalPrice(priceInr: number, discountPct: number): number {
  const pct = Math.min(90, Math.max(0, discountPct || 0));
  return Math.round((priceInr * (100 - pct)) / 100);
}

function familiesOf(colors: string[]): Set<Family> {
  const s = new Set<Family>();
  for (const c of colors) {
    const f = colorFamily(c);
    if (f) s.add(f);
  }
  return s;
}

function colorScore(itemColors: string[], lookFams: Set<Family>, occasionFams: Set<Family>): number {
  const fams = familiesOf(itemColors);
  let score = 0;
  for (const f of fams) {
    if (lookFams.has(f)) score = Math.max(score, 3);
    else if (occasionFams.has(f)) score = Math.max(score, 1.5);
  }
  return score;
}

const MAIN_KINDS: Kind[] = ['ethnic', 'onepiece', 'top', 'bottom', 'layer'];

function hasWord(text: string, words: string[]): boolean {
  const t = text.toLowerCase();
  return words.some((w) => new RegExp(`(^|[^a-z])${w}([^a-z]|$)`).test(t));
}

/** True when a main piece clashes with the occasion (guest colour etiquette or unsuitable fabric). */
function clashes(occ: OccasionDef, role: string, text: string): boolean {
  const colorWords = role === 'bride' || role === 'groom' ? [] : occ.avoidColorWords ?? [];
  return hasWord(text, colorWords) || hasWord(text, occ.avoidMaterialWords ?? []);
}

function slotsForLook(occ: OccasionDef, gender: Gender, index: number): Kind[] {
  let main: Kind[];
  if (occ.style === 'ethnic') main = ['ethnic'];
  else if (occ.style === 'western') main = gender === 'men' || index === 1 ? ['top', 'bottom'] : ['onepiece'];
  else main = index === 1 ? (gender === 'men' ? ['top', 'bottom'] : ['onepiece']) : ['ethnic'];
  return [...main, ...occ.extras];
}

function contextTips(plan: PlanRow, occ: OccasionDef, today: string): string[] {
  const tips: string[] = [];
  const city = plan.city.trim().toLowerCase();
  const month = plan.eventDate ? Number(plan.eventDate.slice(5, 7)) : 0;
  const coldCities = ['delhi', 'new delhi', 'gurgaon', 'gurugram', 'noida', 'jaipur', 'lucknow', 'chandigarh', 'amritsar', 'ludhiana', 'dehradun', 'shimla', 'agra', 'varanasi', 'patna', 'kanpur', 'srinagar', 'jammu', 'manali', 'udaipur', 'jodhpur'];
  const monsoonCities = ['mumbai', 'pune', 'goa', 'kochi', 'cochin', 'mangalore', 'mangaluru', 'kolkata', 'thiruvananthapuram', 'trivandrum', 'bhubaneswar'];
  if (city && month && coldCities.some((c) => city.includes(c)) && [11, 12, 1, 2].includes(month)) {
    tips.push(`Evenings in ${plan.city.trim()} get cold around this time: plan a shawl, velvet layer or bandhgala-style jacket.`);
  }
  if (city && month && monsoonCities.some((c) => city.includes(c)) && month >= 6 && month <= 9) {
    tips.push(`It is monsoon season in ${plan.city.trim()}: skip floor-length hems and suede, and pick quick-dry fabrics.`);
  }
  if (month >= 4 && month <= 6 && occ.group !== 'everyday') {
    tips.push('Summer heat: favour cotton, chanderi, linen and mulmul over heavy silks for daytime events.');
  }
  if (plan.eventDate) {
    const days = daysBetween(today, plan.eventDate);
    if (days >= 0 && days <= 7) tips.push(`Only ${days === 0 ? 'hours' : `${days} day${days === 1 ? '' : 's'}`} to go: lean on your wardrobe and check delivery times before ordering.`);
    else if (days > 7 && days <= 21) tips.push('Order any new pieces soon to leave time for delivery and alterations.');
  }
  return tips;
}

function roleTip(role: string, occ: OccasionDef): string {
  switch (role) {
    case 'bride': return occ.group === 'wedding' ? 'It is your day: plan the main outfit with your designer early, and keep one comfortable change for after the rituals.' : 'Bridal-inspired details (a statement dupatta or jewellery) make this extra special.';
    case 'groom': return occ.group === 'wedding' ? 'Coordinate your colours with the bride\'s outfit for photos, and break in your juttis before the day.' : 'Pick one statement piece and keep the rest classic.';
    case 'family': return 'Family members often coordinate colours: check the family group chat before you buy.';
    case 'host': return 'As the host you will be on your feet greeting people: prioritise comfort and pockets.';
    default: return 'As a guest, aim to complement the hosts rather than outshine them.';
  }
}

interface GenerationContext {
  plan: PlanRow;
  occ: OccasionDef;
  gender: Gender;
  wardrobe: WardrobeRow[];
  catalog: CatalogProduct[];
  today: string;
}

/** Deterministic look builder: wardrobe first, then catalog products that fit the remaining budget. */
export function buildRulesPlan(ctx: GenerationContext): GeneratedPlan {
  const { plan, occ, gender, wardrobe, catalog: cat, today } = ctx;
  const budget = plan.budgetInr;
  const occasionFams = familiesOf(occ.palette);
  const usedWardrobe = new Set<number>();
  const usedProducts = new Set<number>();
  const wardrobeKinds = new Map(wardrobe.map((w) => [w.id, kindOf(w.category, w.name)]));
  const productKinds = new Map(cat.map((p) => [p.id, kindOf(p.category, p.name)]));
  const extraTips = contextTips(plan, occ, today);

  const looks: PlanLook[] = occ.looks.slice(0, 3).map((tpl, index) => {
    const [name, womenText, menText, paletteNames, lookTip] = tpl;
    const lookFams = familiesOf(paletteNames);
    const slots = slotsForLook(occ, gender, index);
    const wardrobeIds: number[] = [];
    const productIds: number[] = [];
    const picked: string[] = [];
    const bought: string[] = [];
    let spent = 0;

    for (const slot of slots) {
      const isMain = MAIN_KINDS.includes(slot);
      const ok = (text: string) => (isMain ? !clashes(occ, plan.role, text) : !hasWord(text, occ.avoidMaterialWords ?? []));
      const wCands = wardrobe
        .filter((w) => wardrobeKinds.get(w.id) === slot && !wardrobeIds.includes(w.id) && ok(`${w.name} ${w.color} ${(w.tags ?? []).join(' ')}`))
        .map((w) => {
          const color = colorScore([w.color], lookFams, occasionFams);
          const reused = usedWardrobe.has(w.id);
          return { w, color, reused, score: color + (w.isFavorite ? 0.5 : 0) + (w.isAvailable ? 0.5 : -1) - (reused ? 2 : 0) };
        })
        .sort((a, b) => b.score - a.score);
      // Main dresses and ethnic sets must suit this look's palette (or the occasion's, if not yet used in
      // another look); separates and extras (shoes, bags) only need to fit the occasion.
      const bestW = wCands[0];
      const strictMain = slot === 'ethnic' || slot === 'onepiece';
      if (bestW && (!strictMain || bestW.color >= 3 || (bestW.color > 0 && !bestW.reused))) {
        wardrobeIds.push(bestW.w.id);
        usedWardrobe.add(bestW.w.id);
        picked.push(bestW.w.name);
        continue;
      }
      if (slot === 'layer' && occ.style !== 'western') continue; // optional extra, don't push a purchase
      if (productIds.length >= 3) continue;
      const remaining = budget > 0 ? budget - spent : Number.POSITIVE_INFINITY;
      const pCands = cat
        .filter((p) => productKinds.get(p.id) === slot && !productIds.includes(p.id) && p.finalPriceInr <= remaining
          && ok(`${p.name} ${p.colors.join(' ')}`) && genderFits(gender, `${p.name} ${p.category}`))
        .map((p) => ({ p, score: colorScore(p.colors, lookFams, occasionFams) - (usedProducts.has(p.id) ? 2 : 0) }))
        .filter((c) => !isMain || c.score > 0)
        .sort((a, b) => b.score - a.score || a.p.finalPriceInr - b.p.finalPriceInr);
      const bestP = pCands[0];
      if (bestP) {
        productIds.push(bestP.p.id);
        usedProducts.add(bestP.p.id);
        spent += bestP.p.finalPriceInr;
        bought.push(`${bestP.p.name} from ${bestP.p.brandName}`);
      }
    }

    const base = gender === 'men' ? menText : gender === 'women' ? womenText : `${womenText} Menswear take: ${menText.charAt(0).toLowerCase()}${menText.slice(1)}`;
    const parts = [base];
    if (picked.length) parts.push(`From your wardrobe: ${picked.join(', ')}.`);
    if (bought.length) parts.push(`To complete it: ${bought.join(', ')}.`);
    if (!picked.length && !bought.length) parts.push('Add matching pieces to your wardrobe and we will build them into this look.');

    const tips = [lookTip, roleTip(plan.role, occ), ...extraTips];
    if (budget > 0 && productIds.length === 0 && !picked.length) tips.push('Nothing in the catalog fits this budget yet; try raising it or adding wardrobe pieces.');
    return {
      name,
      description: parts.join(' '),
      palette: paletteNames,
      wardrobeItemIds: wardrobeIds,
      productIds,
      accessories: occ.accessories.slice(0, 4),
      hairAndGrooming: occ.grooming,
      tips: tips.slice(0, 5),
      shoppingTotalInr: spent,
    };
  });

  return finish('rules', looks, occ, plan.role);
}

function finish(source: 'ai' | 'rules', looks: PlanLook[], occ: OccasionDef, role: string, extraAvoid: string[] = []): GeneratedPlan {
  const avoid = [...occ.avoid];
  if (role === 'bride' || role === 'groom') {
    // Guest-only advice does not apply to the couple.
    for (let i = avoid.length - 1; i >= 0; i--) if (/as a guest|out-dressing/i.test(avoid[i])) avoid.splice(i, 1);
  }
  for (const a of extraAvoid) if (a && !avoid.some((x) => x.toLowerCase() === a.toLowerCase())) avoid.push(a);
  return {
    generatedAt: new Date().toISOString(),
    source,
    looks,
    avoid: avoid.slice(0, 8),
    shoppingTotalInr: looks.reduce((m, l) => Math.max(m, l.shoppingTotalInr), 0),
  };
}

// ---------- AI path ----------

const AI_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['looks', 'avoid'],
  properties: {
    looks: {
      type: 'array',
      minItems: 2,
      maxItems: 3,
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['name', 'description', 'palette', 'wardrobeItemIds', 'productIds', 'accessories', 'hairAndGrooming', 'tips'],
        properties: {
          name: { type: 'string' },
          description: { type: 'string' },
          palette: { type: 'array', items: { type: 'string' } },
          wardrobeItemIds: { type: 'array', items: { type: 'integer' } },
          productIds: { type: 'array', items: { type: 'integer' } },
          accessories: { type: 'array', items: { type: 'string' } },
          hairAndGrooming: { type: 'string' },
          tips: { type: 'array', items: { type: 'string' } },
        },
      },
    },
    avoid: { type: 'array', items: { type: 'string' } },
  },
};

export function textModelConfigured(): boolean {
  const e = (n: string) => (process.env[n] ?? '').trim();
  return Boolean((e('LLM_TEXT_BASE_URL') || e('LLM_BASE_URL')) && e('LLM_TEXT_MODEL'));
}

const str = (v: unknown, max: number): string => (typeof v === 'string' ? v.trim().slice(0, max) : '');
const strList = (v: unknown, maxItems: number, maxLen: number): string[] =>
  Array.isArray(v) ? v.map((x) => str(x, maxLen)).filter(Boolean).slice(0, maxItems) : [];
const idList = (v: unknown, allowed: Set<number>, max: number): number[] => {
  if (!Array.isArray(v)) return [];
  const out: number[] = [];
  for (const x of v) {
    const n = typeof x === 'number' ? x : Number(x);
    if (Number.isInteger(n) && allowed.has(n) && !out.includes(n)) out.push(n);
    if (out.length >= max) break;
  }
  return out;
};

/** Validate the model's JSON: drop unknown ids, enforce the budget, clamp text. Returns null if unusable. */
export function sanitizeAiPlan(raw: Record<string, unknown>, ctx: GenerationContext): GeneratedPlan | null {
  const wardrobeIds = new Set(ctx.wardrobe.map((w) => w.id));
  const priceById = new Map(ctx.catalog.map((p) => [p.id, p.finalPriceInr]));
  const productIdSet = new Set(priceById.keys());
  const budget = ctx.plan.budgetInr;
  const rawLooks = Array.isArray(raw.looks) ? raw.looks.slice(0, 3) : [];
  const looks: PlanLook[] = [];
  for (const r of rawLooks) {
    if (!r || typeof r !== 'object') continue;
    const l = r as Record<string, unknown>;
    const name = str(l.name, 60);
    const description = str(l.description, 600);
    if (!name || !description) continue;
    const productIds: number[] = [];
    let spent = 0;
    for (const id of idList(l.productIds, productIdSet, 6)) {
      const price = priceById.get(id)!;
      if (budget > 0 && spent + price > budget) continue;
      productIds.push(id);
      spent += price;
      if (productIds.length >= 4) break;
    }
    looks.push({
      name,
      description,
      palette: strList(l.palette, 5, 30),
      wardrobeItemIds: idList(l.wardrobeItemIds, wardrobeIds, 8),
      productIds,
      accessories: strList(l.accessories, 6, 120),
      hairAndGrooming: str(l.hairAndGrooming, 400),
      tips: strList(l.tips, 5, 240),
      shoppingTotalInr: spent,
    });
  }
  if (looks.length < 2) return null;
  for (const l of looks) if (l.palette.length === 0) l.palette = ctx.occ.palette.slice(0, 3);
  return finish('ai', looks, ctx.occ, ctx.plan.role, strList(raw.avoid, 6, 200));
}

async function callModel(ctx: GenerationContext): Promise<Record<string, unknown>> {
  const { plan, occ, gender, wardrobe, catalog: cat } = ctx;
  const system = [
    'You are an expert Indian fashion stylist for FashionVerse. You plan complete outfits for Indian occasions,',
    'weddings and festivals, with culturally accurate and respectful advice. Reply with JSON only.',
    'Rules: create 2 or 3 distinct looks. Prefer the user\'s own wardrobe pieces first (use their ids in wardrobeItemIds).',
    'Only use ids from the lists you are given. Suggest catalog products (productIds) only to fill gaps.',
    plan.budgetInr > 0 ? `Each look's products must cost at most ₹${plan.budgetInr} in total (use the final price).` : 'There is no fixed budget, but suggest at most 3 products per look.',
    'Keep text specific and practical; palette is a list of colour names; tips are short sentences.',
  ].join(' ');
  const prompt = JSON.stringify({
    occasion: { id: occ.id, label: occ.label, dressCode: occ.dressCode, etiquette: occ.etiquette, typicalPalette: occ.palette },
    event: {
      title: plan.title, date: plan.eventDate || 'not set', city: plan.city || 'not set', role: plan.role,
      budgetInr: plan.budgetInr, notes: plan.notes, wears: gender === 'all' ? 'any / fluid' : gender === 'men' ? 'menswear' : 'womenswear',
    },
    wardrobe: wardrobe.map((w) => ({ id: w.id, name: w.name, category: w.category, color: w.color, tags: (w.tags ?? []).slice(0, 5) })),
    catalog: cat.map((p) => ({ id: p.id, name: p.name, brand: p.brandName, category: p.category, colors: p.colors.slice(0, 4), finalPriceInr: p.finalPriceInr })),
  });
  return generateJson({ system, prompt, schema: AI_SCHEMA, schemaName: 'occasion_plan', temperature: 0.5, maxTokens: 3000 });
}

// ---------- data loading ----------

async function loadWardrobe(userId: number): Promise<WardrobeRow[]> {
  return db
    .select({
      id: wardrobeItems.id, name: wardrobeItems.name, category: wardrobeItems.category, color: wardrobeItems.color,
      imageUrl: wardrobeItems.imageUrl, tags: wardrobeItems.tags, isFavorite: wardrobeItems.isFavorite, isAvailable: wardrobeItems.isAvailable,
    })
    .from(wardrobeItems)
    .where(eq(wardrobeItems.userId, userId))
    .orderBy(desc(wardrobeItems.isFavorite), desc(wardrobeItems.createdAt))
    .limit(150);
}

/** A relevant, pre-filtered slice of the catalog: in stock, within budget, scored by kind and colour. */
async function loadCatalogSlice(occ: OccasionDef, gender: Gender, budget: number, limit = 40): Promise<CatalogProduct[]> {
  const conditions = [eq(products.inStock, true)];
  if (budget > 0) {
    conditions.push(sql`round(${products.priceInr} * (100 - least(greatest(${products.discountPct}, 0), 90)) / 100.0) <= ${budget}`);
  }
  const rows = await db
    .select({
      id: products.id, name: products.name, category: products.category, colors: products.colors,
      priceInr: products.priceInr, discountPct: products.discountPct, brandName: brands.name,
    })
    .from(products)
    .innerJoin(brands, eq(products.brandId, brands.id))
    .where(and(...conditions))
    .orderBy(desc(products.clicksCount), desc(products.createdAt))
    .limit(400);

  const wanted = new Set<Kind>(occ.style === 'ethnic' ? ['ethnic', ...occ.extras] : occ.style === 'western' ? ['onepiece', 'top', 'bottom', ...occ.extras] : ['ethnic', 'onepiece', 'top', 'bottom', ...occ.extras]);
  const occFams = familiesOf(occ.palette);
  return rows
    .map((r) => ({ ...r, colors: Array.isArray(r.colors) ? r.colors : [], finalPriceInr: finalPrice(r.priceInr, r.discountPct) }))
    .filter((p) => wanted.has(kindOf(p.category, p.name)) && genderFits(gender, `${p.name} ${p.category}`))
    .map((p) => ({ p, score: colorScore(p.colors, occFams, occFams) + (kindOf(p.category, p.name) === 'ethnic' && occ.style !== 'western' ? 1 : 0) }))
    .sort((a, b) => b.score - a.score)
    .slice(0, limit)
    .map((x) => x.p);
}

export class NoCreditsError extends Error {}

async function hasCredit(userId: number): Promise<boolean> {
  const [row] = await db.select({ balance: aiCredits.balance }).from(aiCredits).where(eq(aiCredits.userId, userId)).limit(1);
  return !row || row.balance >= 1; // no row yet = default starter balance
}

/**
 * Generate looks for a plan. Uses the model when configured and `useAi` is true
 * (charging 1 credit only on success), and the rules engine otherwise or on model failure.
 */
export async function generatePlan(plan: PlanRow, genderPreference: string, useAi: boolean): Promise<GeneratedPlan> {
  const occ = getOccasion(plan.occasion) ?? getOccasion('other')!;
  const gender = genderFor(plan.role, genderPreference);
  const [wardrobe, cat] = await Promise.all([loadWardrobe(plan.userId), loadCatalogSlice(occ, gender, plan.budgetInr)]);
  const ctx: GenerationContext = { plan, occ, gender, wardrobe, catalog: cat, today: todayIso() };

  if (useAi && textModelConfigured()) {
    if (!(await hasCredit(plan.userId))) throw new NoCreditsError('You are out of AI credits.');
    try {
      const raw = await callModel({ ...ctx, wardrobe: wardrobe.slice(0, 80) });
      const result = sanitizeAiPlan(raw, { ...ctx, wardrobe: wardrobe.slice(0, 80) });
      if (result) {
        try {
          await consumeAiCredit(plan.userId, 1);
        } catch {
          throw new NoCreditsError('You are out of AI credits.');
        }
        // Keep the rule-based practical tips (weather, timing) the model may not know.
        const extra = contextTips(plan, occ, ctx.today);
        for (const l of result.looks) for (const t of extra) if (l.tips.length < 6 && !l.tips.includes(t)) l.tips.push(t);
        return result;
      }
      console.error('Occasion plan: model reply was unusable, using rules.');
    } catch (err) {
      if (err instanceof NoCreditsError) throw err;
      console.error('Occasion plan AI generation failed, using rules:', err);
    }
  }
  return buildRulesPlan(ctx);
}

// ---------- expansion for the client ----------

export async function expandPlan(row: PlanRow) {
  const plan = (row.plan ?? {}) as Partial<GeneratedPlan>;
  const looks = Array.isArray(plan.looks) ? plan.looks : [];
  const wIds = [...new Set(looks.flatMap((l) => l.wardrobeItemIds ?? []))].filter(Number.isInteger);
  const pIds = [...new Set(looks.flatMap((l) => l.productIds ?? []))].filter(Number.isInteger);
  const [wRows, pRows] = await Promise.all([
    wIds.length
      ? db.select({ id: wardrobeItems.id, name: wardrobeItems.name, category: wardrobeItems.category, color: wardrobeItems.color, imageUrl: wardrobeItems.imageUrl })
        .from(wardrobeItems).where(and(inArray(wardrobeItems.id, wIds), eq(wardrobeItems.userId, row.userId)))
      : Promise.resolve([]),
    pIds.length
      ? db.select({
        id: products.id, name: products.name, brandName: brands.name, priceInr: products.priceInr, discountPct: products.discountPct,
        imageUrl: products.imageUrl, merchantUrl: products.merchantUrl, inStock: products.inStock,
      }).from(products).innerJoin(brands, eq(products.brandId, brands.id)).where(inArray(products.id, pIds))
      : Promise.resolve([]),
  ]);
  const wMap = new Map(wRows.map((w) => [w.id, w]));
  const pMap = new Map(pRows.map((p) => [p.id, p]));
  return {
    ...row,
    plan: looks.length
      ? {
        ...plan,
        looks: looks.map((l) => ({
          ...l,
          paletteSwatches: (l.palette ?? []).map(swatch),
          wardrobeItems: (l.wardrobeItemIds ?? []).map((id) => wMap.get(id)).filter(Boolean),
          products: (l.productIds ?? []).map((id) => pMap.get(id)).filter(Boolean),
        })),
      }
      : null,
  };
}
