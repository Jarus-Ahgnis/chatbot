import os
import json
import google.generativeai as genai
from flask import Flask, render_template, request, jsonify
from supabase import create_client, Client
from dotenv import load_dotenv
from flask_cors import CORS
import logging

# --- Basic Setup ---
load_dotenv()
app = Flask(__name__)
CORS(app)
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# --- API Client Initialization ---
supabase_url = os.environ.get("SUPABASE_URL")
supabase_key = os.environ.get("SUPABASE_KEY") # This MUST be the ANON PUBLIC key

if not supabase_url or not supabase_key:
    logging.error("Supabase URL or Key is missing. Please check your .env file.")
else:
    logging.info(f"Initializing Supabase client for URL: {supabase_url}")

supabase: Client = create_client(supabase_url, supabase_key)

gemini_api_key = os.environ.get("GEMINI_API_KEY")
if gemini_api_key:
    genai.configure(api_key=gemini_api_key)
else:
    logging.warning("GEMINI_API_KEY not found. Smart Draft feature will be disabled.")

user_sessions = {}

# --- Gemini API Helper ---
def generate_formal_complaint(description):
    if not gemini_api_key:
        return {"title": "Complaint Report", "formal_description": description}
    try:
        model = genai.GenerativeModel('gemini-pro')
        prompt = f"Rewrite the following user grievance into a formal complaint with a short title. The user said: \"{description}\". Provide the output in JSON format with keys 'title' and 'formal_description'."
        response = model.generate_content(prompt)
        cleaned_response = response.text.strip().replace('```json', '').replace('```', '').strip()
        result = json.loads(cleaned_response)
        return result
    except Exception as e:
        logging.error(f"Error calling Gemini API: {e}")
        return {"title": "Complaint Report", "formal_description": description}

# --- Routes ---
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/chat', methods=['POST'])
def chat():
    session_id = request.form.get('session_id', 'default_user')
    user_message = request.form.get('message', '').lower().strip()
    
    if session_id not in user_sessions:
        user_sessions[session_id] = {'state': 'AWAITING_GREETING', 'data': {}}

    session = user_sessions[session_id]
    state = session.get('state')
    bot_response = ""
    is_complete = False

    # --- FULL CONVERSATION STATE MACHINE ---
    if state == 'AWAITING_GREETING':
        bot_response = "Welcome! I'm here to help you report a community grievance. Please select the category of your complaint to begin."
        session['state'] = 'AWAITING_TYPE'

    elif state == 'AWAITING_TYPE':
        valid_types = ['municipality', 'corruption', 'crime']
        if user_message in valid_types:
            session['data']['type'] = user_message
            bot_response = f"Thank you for selecting **{user_message.capitalize()}**. Please provide a detailed description of the issue."
            session['state'] = 'AWAITING_DESCRIPTION'
        else:
            bot_response = "Invalid selection. Please choose one of the three main categories to start."

    elif state == 'AWAITING_DESCRIPTION':
        original_description = request.form.get('message')
        if not original_description or len(original_description) < 15:
             bot_response = "Please provide a more detailed description to help us understand the issue clearly."
             return jsonify({'response': bot_response, 'state': session.get('state')})

        session['data']['original_description'] = original_description
        draft = generate_formal_complaint(original_description)
        session['data']['title'] = draft['title']
        session['data']['formal_description'] = draft['formal_description']
        
        bot_response = (
            "Thank you. Using AI, I've drafted a formal version of your complaint for clarity. Please review it:\n\n"
            f"**Title:** {draft['title']}\n"
            f"**Description:** {draft['formal_description']}\n\n"
            "Shall I proceed with this version? Please approve or use your original text."
        )
        session['state'] = 'AWAITING_DRAFT_APPROVAL'

    elif state == 'AWAITING_DRAFT_APPROVAL':
        if 'yes' in user_message:
            session['data']['final_description'] = session['data']['formal_description']
            bot_response = "Great! The formal version is saved. Now, could you please share your location? This is crucial for routing your complaint."
        elif 'no' in user_message:
            session['data']['final_description'] = session['data']['original_description']
            session['data']['title'] = "User-Provided Complaint"
            bot_response = "Understood. We will use your original text. Now, could you please share your location? This is crucial for routing your complaint."
        else:
            bot_response = "Please click **Approve** or **Use Original** to continue."
            return jsonify({'response': bot_response, 'state': session.get('state')})
        session['state'] = 'AWAITING_LOCATION'

    elif state == 'AWAITING_LOCATION':
        lat = request.form.get('latitude')
        lon = request.form.get('longitude')
        
        if lat and lon:
            session['data']['latitude'] = float(lat)
            session['data']['longitude'] = float(lon)
            bot_response = "Location received. Lastly, you can upload a photo or file as evidence. If you don't have any, just type 'skip'."
        elif 'skip' in user_message:
            session['data']['latitude'] = None
            session['data']['longitude'] = None
            bot_response = "Okay, we'll proceed without the location. You can now upload evidence, or type 'skip' to finish."
        else:
            bot_response = "Could not retrieve location. Please try again or type 'skip'."
            return jsonify({'response': bot_response, 'state': session.get('state')})
        session['state'] = 'AWAITING_EVIDENCE'

    elif state == 'AWAITING_EVIDENCE':
        evidence_url = None
        if 'evidence' in request.files and request.files['evidence'].filename != '':
            file = request.files['evidence']
            file_path_in_bucket = f"{session_id}/{file.filename}"
            try:
                file_bytes = file.read()
                file.seek(0)
                supabase.storage.from_("evidence").upload(
                    file_path_in_bucket, 
                    file_bytes, 
                    {"content-type": file.content_type, "cache-control": "3600", "upsert": "true"}
                )
                evidence_url = supabase.storage.from_("evidence").get_public_url(file_path_in_bucket)
            except Exception as e:
                logging.error(f"File Upload Error: {e}")
        
        session['data']['evidence_url'] = evidence_url
        
        try:
            complaint_data = {
                'complaint_type': session['data'].get('type'),
                'title': session['data'].get('title'),
                'description': session['data'].get('final_description'),
                'latitude': session['data'].get('latitude'),
                'longitude': session['data'].get('longitude'),
                'evidence_url': session['data'].get('evidence_url')
            }
            
            logging.info(f"Attempting to insert complaint: {complaint_data}")
            insert_response = supabase.table('complaints').insert(complaint_data).execute()
            
            if hasattr(insert_response, 'error') and insert_response.error:
                raise Exception(f"Supabase insert failed: {insert_response.error.message}")
            elif "violates row-level security policy" in str(insert_response.data):
                 raise Exception("Supabase RLS policy is blocking the insert operation.")

            dept_type = session['data'].get('type')
            dept_info_response = supabase.table('departments').select('*').eq('type', dept_type).execute()

            if not dept_info_response.data:
                logging.error(f"Could not find department info for type: {dept_type}")
                bot_response = ("Thank you! Your report has been submitted successfully, but we could not retrieve department contact details. This window will close shortly.")
            else:
                dept = dept_info_response.data[0]
                bot_response = (f"Thank you! Your report has been submitted successfully. For follow-up, you may contact **{dept.get('head_name', 'N/A')}** at **{dept.get('department_name', 'N/A')}** by calling **{dept.get('head_phone_number', 'N/A')}**. This window will close shortly.")

            is_complete = True
            if session_id in user_sessions:
                 del user_sessions[session_id]

        except Exception as e:
            logging.error(f"Database Submission or Finalization Error: {e}")
            bot_response = "A critical error occurred while submitting your complaint. Please check the server logs and your Supabase policies. Your session has been reset."
            session['state'] = 'AWAITING_GREETING'

    return jsonify({'response': bot_response, 'state': session.get('state'), 'is_complete': is_complete})


if __name__ == '__main__':
    app.run(debug=True, port=5000)

