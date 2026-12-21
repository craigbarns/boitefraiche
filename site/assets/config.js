/**
 * Boîte Fraîche — configuration à brancher avant mise en ligne.
 *
 * 1. Créez UN Payment Link Stripe (abonnement mensuel 49 € HT — « Le pack du 13 »)
 *    et collez l'URL ici. Tant que le champ est vide, le bouton "Précommander"
 *    ouvre le formulaire de liste d'attente (email) à la place.
 * 2. Créez un formulaire Formspree / Brevo / Tally et collez l'endpoint ici
 *    pour recevoir les emails des visiteurs. Vide = pas d'envoi (mode démo).
 * 3. Remplacez l'email de contact.
 */
window.BF_CONFIG = {
  paymentLink: "",         // ex. "https://buy.stripe.com/xxxxxxxxxxxx"
  formEndpoint: "",        // ex. "https://formspree.io/f/xxxxxxxx"
  contactEmail: "bonjour@boitefraiche.fr"
};
