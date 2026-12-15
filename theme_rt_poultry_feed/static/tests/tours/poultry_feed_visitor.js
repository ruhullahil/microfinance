import { registry } from "@web/core/registry";

// A visitor sees the hero numbers count up, switches the feed range to fish
// feed, opens the feeds mega menu and goes to the contact form.
registry.category("web_tour.tours").add("theme_rt_poultry_feed_visitor", {
    url: "/",
    steps: () => [
        {
            content: "The first hero number counts up to its end value",
            trigger: ".s_pf_hero .s_animated_number_value:contains(35)",
        },
        {
            content: "Open the fish and shrimp feed tab",
            trigger: ".s_pf_feed_range .nav-link:contains(Fish)",
            run: "click",
        },
        {
            content: "Fish feeds are shown",
            trigger: ".s_pf_feed_range .tab-pane.active .pf_feed_card h5:contains(Shrimp Grower)",
        },
        {
            content: "Open the Our Feeds mega menu",
            trigger: "header#top .o_mega_menu_toggle:contains(Our Feeds)",
            run: "click",
        },
        {
            content: "Go to the dealer contact from the mega menu",
            trigger: ".s_mega_menu_pf_feeds a.btn:contains(Find a Dealer)",
            run: "click",
            expectUnloadPage: true,
        },
        {
            content: "The contact form has the division list",
            trigger: ".s_pf_contact select[name='Inquiry Division']",
        },
    ],
});
