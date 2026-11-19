# Garden Table · AI Meal Logger

Garden Table is a Thai-language food journal. You can explore two example meals, record a portion of the sample banana, and see how your choice changes the energy and macronutrient totals. In the personal journal, a verified account has its own meal history.

### Try the app

Run Python 3.11–3.13 in the repository folder.

```sh
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Start with the demo, which works with the bundled images and food reference. Click **เปิดสมุดมื้ออาหารส่วนตัว** for the member journal. After signing in, open **บันทึกมื้ออาหาร** and choose **ถ่ายรูปจากกล้อง** to take a photo or **อัปโหลดจากอัลบั้ม** to select one. On a phone, allow camera access if your browser asks. Send the photo for analysis, review the suggested ingredients and weights, then confirm the portion you ate. Each stored ingredient links to its USDA food reference. The nutrition estimates depend on the foods identified and the portion you confirm.

### Connect a personal journal

1. Create a dedicated free Supabase project. Run `personal_meals.sql` once. In Supabase Auth, enable Google. Create a Web application client in Google Auth Platform; give it the HTTPS callback URL displayed by Supabase. Enter the Google client ID and secret in Supabase only. Add the exact deployed Streamlit address (with a trailing slash) to the Supabase redirect allowlist, and set the Site URL. During local development add the exact local app address as well. Register the final app audience in Google before opening sign-in to all users. Streamlit uses the project URL and **publishable** key. [Supabase Google setup](https://supabase.com/docs/guides/auth/social-login/auth-google)
2. Create a MongoDB Atlas Free cluster with a database user restricted to `readWrite` on `dads5001_meal_logger`. Allow the deployment's outbound addresses in Atlas. [Streamlit outbound addresses](https://docs.streamlit.io/deploy/streamlit-community-cloud/status)
3. In Make, use a dedicated authenticated custom webhook, a Gemini image-analysis module, then a webhook response. Accept `mime_type` and `image_base64`. Return JSON with `menu_name` and `ingredients`, an array of objects with `item`, numeric `grams` and an English `usda_query`. Check the Make credit balance, Gemini project billing status and scenario data retention settings before enabling the scenario.
4. Enter the values shown in `.streamlit/secrets.example.toml` in the host's **Secrets** settings. For local development the private file is `.streamlit/secrets.toml`. Activate `free_confirmed` only for an unbilled Gemini project and the Make free plan. An optional USDA key is supported. [USDA API](https://fdc.nal.usda.gov/api-guide)
5. On Streamlit Community Cloud select the repository, branch and `app.py`. Use a verified test account to check sign-in, save, history and sign-out on the hosted URL before inviting others.

### Data and free usage

Supabase stores totals and the owner ID. Row-level policies allow a signed-in member to insert and read their own rows. The server queries MongoDB with the verified owner ID and the meal ID for ingredient details. A meal is shown as saved after the app reads back both records.

The image-analysis pilot is for adults in Thailand. Send a photo of food that you can share. The app removes EXIF metadata, sends only the resized image to Make and Gemini, and stores ingredients and totals in the journal. Google can use submissions to its unpaid service to improve its products, and reviewers may see them. Personal or sensitive information should stay out of photos. [Gemini API terms](https://ai.google.dev/gemini-api/terms)

All accounts share a single monthly allowance, with 333 image-analysis requests by default and no per-account daily allowance. The upload page shows the allowance, requests used, and requests remaining before submission. The allowance resets at midnight Bangkok time on the first day of the month. A request is counted when its slot is reserved, so a failed provider request can count. History and the offline demo remain available after the allowance runs out.

To change the allowance, set a positive integer such as `analysis_monthly_limit = 333` in the `[meal]` section of Streamlit Secrets. At the observed three Make credits per image, 333 image requests would use around 999 out of the 1,000 monthly Make Free credits. Other scenarios in the same organization share this balance, and Gemini's API quota also applies. [Make credits](https://www.make.com/pricing)

The banana reference is USDA FoodData Central ID 173944. Sample banana photo by Evan-Amos, resized, CC BY-SA 3.0. [Food reference](https://fdc.nal.usda.gov/food-details/173944/nutrients) · [Original photo](https://commons.wikimedia.org/wiki/File:Banana-Single.jpg) · [Image license](https://creativecommons.org/licenses/by-sa/3.0/)
