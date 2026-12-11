import { registry } from "@web/core/registry";

// A shopper adds a product to the cart from a live product card on the
// homepage, then finds it in the cart.
registry.category("web_tour.tours").add("theme_rt_organic_food_add_to_cart", {
    url: "/",
    steps: () => [
        {
            content: "Live product cards are loaded in the New Products tabs",
            trigger: ".s_rt_product_tabs .tab-pane.active .rt_card button[name='add_to_cart']",
        },
        {
            content: "The first card shows its weight and price",
            trigger: ".s_rt_product_tabs .tab-pane.active .rt_card:first .rt_card_unit:contains(g)",
        },
        {
            content: "Add the first product to the cart",
            trigger: ".s_rt_product_tabs .tab-pane.active .rt_card:first button[name='add_to_cart']",
            run: "click",
        },
        {
            content: "The cart counter shows one item",
            trigger: ".my_cart_quantity:contains(1)",
        },
        {
            content: "Open the cart",
            trigger: "a[href='/shop/cart']",
            run: "click",
            expectUnloadPage: true,
        },
        {
            content: "The product is in the cart",
            trigger: "#cart_products:contains(Sundarban Honey), .o_cart_product:contains(Sundarban Honey)",
        },
    ],
});
