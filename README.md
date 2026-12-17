<div align="center">

# FashionVerse

**A fashion social network with shopping, AI styling and size intelligence built in.**

Share looks · find what fits · plan what to wear · shop, sell and rent · earn as a creator or brand

<br />

<img src="docs/screenshots/home.jpg" alt="FashionVerse home feed" width="100%" />

</div>

<br />

## Highlights

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/product-fit.jpg" alt="Product page with size recommendation" />
      <h3>Know your size before you buy</h3>
      Add your measurements once. Every product shows your best size, how each size will fit, and why, from the brand's own size chart.
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/shop-assistant.jpg" alt="Shopping assistant results" />
      <h3>Shopping Assistant</h3>
      Describe what you need in plain words. It checks the whole catalogue and shows only the pieces that actually match, with the reason for each.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/ai-stylist.jpg" alt="AI stylist answer" />
      <h3>AI Stylist</h3>
      Ask what to wear, build a full outfit for an occasion, get feedback on an outfit photo, or try a piece on before buying.
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/wardrobe.jpg" alt="Digital wardrobe" />
      <h3>Digital wardrobe</h3>
      Photograph what you own, track how often you wear it and its cost per wear, build outfits and plan them on a calendar.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/explore.jpg" alt="Explore the catalogue" />
      <h3>Explore and shop</h3>
      Browse verified fashion houses and creators, filter by colour, budget and category, and buy straight from the brand.
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/occasions.jpg" alt="Occasion planner" />
      <h3>Occasion planner</h3>
      Weddings, festivals and everyday events: complete looks from your wardrobe, plus pieces to shop within budget.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/community.jpg" alt="Communities and outfit battles" />
      <h3>Communities and battles</h3>
      Style challenges, outfit-vs-outfit votes, a leaderboard and interest-based communities.
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/ai-stylist-dark.jpg" alt="Dark mode" />
      <h3>Light and dark</h3>
      Every screen works in both themes.
    </td>
  </tr>
</table>

## On your phone

<div align="center">
  <img src="docs/screenshots/mobile.jpg" alt="FashionVerse on mobile: feed, product size recommendation and AI stylist" width="100%" />
</div>

<details>
<summary><b>Dark mode home</b></summary>
<br />
<img src="docs/screenshots/home-dark.jpg" alt="Home feed in dark mode" width="100%" />
</details>

## What's inside

| | |
|---|---|
| **Web app** | React 19, Vite, Tailwind CSS 4, Express, Drizzle ORM |
| **Database** | PostgreSQL |
| **AI models** | Self-hosted through any OpenAI-compatible server: GPT-OSS-120B for text, Qwen for photos |
| **Fit engine** | Python FastAPI service with a LightGBM size model, trained in the background with Celery and Redis |
| **Deployment** | Docker Compose |

Brands and creators get their own tools in the Marketplace: an AI Listing Assistant that writes and checks product listings, size charts, creator campaigns, affiliate links, stylist bookings and payouts.

## Run it

```bash
cp .env.example .env        # set your model server URLs and secrets
docker compose up -d --build
```

Then open **http://localhost:3000**.

## Learn more

- [FEATURES.md](FEATURES.md): every feature and who it is for
- [architecture.html](architecture.html): how the pieces fit together (download and open it in a browser)
